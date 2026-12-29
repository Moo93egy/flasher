#!/usr/bin/env python3
"""Builds the site into _site: reads catalog.json, fetches the newest public builds, checks them, writes the page.

  python tools/build.py [--pio DIR]     DIR holds the output of tools/build_pio.sh
"""
import argparse, concurrent.futures, hashlib, html, io, json, os, pathlib, re, shutil, time, urllib.parse, urllib.request

from PIL import Image

import images

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "_site"
CAT = json.loads((ROOT / "catalog.json").read_text())
OWNER = CAT["owner"]
esc = lambda s: html.escape(str(s), quote=True)


def get(url, tries=3, cache={}):
    if url not in cache:
        cache[url] = fetch(url, tries)
    return cache[url]


def fetch(url, tries):
    headers = {"User-Agent": "flasher-build"}
    if url.startswith("https://api.github.com/") and os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    for n in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as r:
                return r.read()
        except OSError as e:
            if n == tries - 1 or getattr(e, "code", 0) == 404:
                raise SystemExit(f"{url}: {e}")
            time.sleep(3 * (n + 1))


def raw(repo, path, ref="HEAD"):
    return get(f"https://raw.githubusercontent.com/{OWNER}/{repo}/{ref}/{urllib.parse.quote(path)}")


def releases(repo, cache={}):
    if repo not in cache:
        cache[repo] = json.loads(get(f"https://api.github.com/repos/{OWNER}/{repo}/releases?per_page=100"))
    return cache[repo]


def asset(release, name):
    a = next((a for a in release["assets"] if a["name"] == name), None)
    if not a:
        raise SystemExit(f"{release['html_url']} has no {name}")
    return a


def fetch_asset(a):
    data = get(a["browser_download_url"])
    if a.get("digest") and a["digest"] != "sha256:" + hashlib.sha256(data).hexdigest():
        raise SystemExit(f"{a['name']} does not match GitHub's digest")
    return data


def picture(repo, path, name, width=720):
    im = Image.open(io.BytesIO(raw(repo, path)))
    im = im.convert("RGB")
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    im.save(OUT / "img" / f"{name}.webp", quality=86, method=6, lossless=im.width <= 320)
    return f'src="img/{name}.webp" width="{im.width}" height="{im.height}"'


def size(n):
    return f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{max(1, round(n / 1e3))} KB"


# ---------------------------------------------------------------- firmware

def write_option(fw, version, opt_id, parts, keeps):
    """parts: [(filename, offset, bytes)]. Checks them, then writes the files and the manifest."""
    try:
        images.check([(o, d) for _, o, d in parts], fw["chip"], fw["flash_mb"], keeps)
    except images.BadImage as e:
        raise SystemExit(f"{fw['id']} {version} {opt_id}: {e}")
    folder = OUT / "firmware" / fw["id"] / version
    folder.mkdir(parents=True, exist_ok=True)
    for name, _, data in parts:
        (folder / name).write_bytes(data)
    manifest = {
        "name": fw["name"], "version": version,
        # Without this the installer erases the whole flash, saved worlds and settings included.
        "new_install_prompt_erase": True,
        "new_install_improv_wait_time": 0,
        "builds": [{"chipFamily": fw["chip"], "parts": [{"path": n, "offset": o} for n, o, _ in parts]}],
    }
    (folder / f"{opt_id}.json").write_text(json.dumps(manifest, indent=1))
    return {"manifest": f"firmware/{fw['id']}/{version}/{opt_id}.json", "folder": f"firmware/{fw['id']}/{version}",
            "files": [(n, o, len(d), hashlib.sha256(d).hexdigest()) for n, o, d in parts]}


def from_release(fw):
    src = fw["source"]
    stable = [r for r in releases(fw["repo"]) if not r["draft"] and not r["prerelease"]]
    latest = max(stable, key=lambda r: r["published_at"])
    tested = src.get("tested_version")
    wanted = [latest]
    if tested and latest["tag_name"].lstrip("v") != tested:
        wanted += [r for r in stable if r["tag_name"].lstrip("v") == tested]
    options = []
    for r in wanted:
        version = r["tag_name"].lstrip("v")
        for o in src["options"]:
            parts = []
            for p in o["parts"]:
                name = p["asset"].format(version=version)
                data = fetch_asset(asset(r, name))
                if "slice" in p:
                    a, b = (int(x, 16) for x in p["slice"])
                    data = data[a:b].rstrip(b"\xff")
                    data += b"\xff" * (-len(data) % 16)
                    name = f"{fw['id']}-{version}-{p['name']}.bin"
                parts.append((name, int(p["offset"], 16), data))
            w = write_option(fw, version, o["id"], parts, o["keeps"])
            state = ""
            if tested:
                state = "Tested on a real device" if version == tested else "Newest, tested on a PC only so far"
            options.append({**w, "label": o["label"], "note": o["note"], "version": version, "state": state})
    links = [(d["label"], asset(latest, d["asset"].format(version=latest["tag_name"].lstrip("v")))) for d in fw.get("downloads", [])]
    return options, links


def from_pio(fw, pio):
    folder = pio / fw["id"]
    version = "build " + fw["source"]["ref"]
    parts = [(n + ".bin", o, (folder / (n + ".bin")).read_bytes())
             for n, o in (("bootloader", images.BOOTLOADER_AT[fw["chip"]]), ("partitions", 0x8000), ("boot_app0", 0xE000), ("firmware", 0x10000))]
    w = write_option(fw, fw["source"]["ref"], "install", parts, ["nvs"])
    return [{**w, "label": fw["name"] + ",", "version": version, "state": "Built from the public source by this site, not yet tried on a board from here",
             "note": "Replaces the firmware on the board. Saved Wi-Fi settings are kept, as long as you leave \"Erase device\" unticked."}], []


def steps(items):
    return "<ul>" + "".join(f"<li>{esc(i)}</li>" for i in items) + "</ul>"


def firmware_card(fw, pio, device):
    options, links = from_release(fw) if fw["source"]["kind"] == "release" else from_pio(fw, pio)
    releases_differ = len({o["version"] for o in options}) > 1
    many = len(options) > 1
    e = [f'<article class="fw" id="{fw["id"]}"><div class="intro"><div><h3>{esc(fw["name"])}</h3><p>{esc(fw["text"])}</p>']
    repo = f"https://github.com/{OWNER}/{fw['repo']}"
    readme = f"{repo}/blob/HEAD/{fw['readme']}" if "readme" in fw else f"{repo}#readme"
    e.append(f'<p class="small"><a href="{readme}">Manual and source</a></p></div>')
    if fw.get("image"):
        e.append(f'<img class="shot" {picture(fw["repo"], fw["image"], fw["id"])} alt="{esc(fw.get("image_alt", fw["name"] + " running"))}" loading="lazy">')
    e.append('</div><ol class="steps">')
    question = fw.get("question", "Choose a version") if many else "What you get"
    e.append(f'<li><h4>{esc(question)}</h4>')
    if many:
        e.append(f'<fieldset><legend class="vh">{esc(question)}</legend>')
    for n, o in enumerate(options):
        label = f'{o["label"]} {o["version"]}' if releases_differ or not many else o["label"]
        detail = " ".join(x for x in (f'<b>{esc(o["state"])}.</b>' if o["state"] else "", esc(o["note"])) if x)
        if many:
            e.append(f'<label class="choice"><input type="radio" name="{fw["id"]}" value="{esc(o["manifest"])}"{" checked" if n == 0 and "question" not in fw else ""}><span><strong>{esc(label)}</strong><small>{detail}</small></span></label>')
        else:
            e.append(f'<p class="choice"><span><strong>{esc(label)}</strong><small>{detail}</small></span></p>')
    if many:
        e.append("</fieldset>")
        if not releases_differ:
            e.append(f'<p class="small">Both install version {esc(options[0]["version"])}.</p>')
    if releases_differ and fw.get("warn_untested"):
        e.append(f'<p class="warn">{esc(fw["warn_untested"].format(latest=options[0]["version"], tested=fw["source"]["tested_version"]))}</p>')
    e.append(f'</li><li><h4>Connect it</h4>{steps(fw["connect"])}</li>')
    e.append(f'<li class="do"><h4>Flash it</h4><p class="can">A window opens. Pick the port, press <b>Install</b>, leave <b>Erase device</b> unticked unless you want to wipe everything, and keep this page open until it says it is complete.</p>'
             f'<esp-web-install-button data-fw="{fw["id"]}" manifest="{esc(options[0]["manifest"])}"><button slot="activate" class="go"{" disabled" if many and "question" in fw else ""}>Flash the {esc(device["name"])}</button>'
             '<span slot="unsupported"></span><span slot="not-allowed" class="no">Flashing needs the https address of this page.</span></esp-web-install-button>'
             + (f'<p class="answer can js-only"><b>Answer step 1 first.</b></p>' if many and "question" in fw else "") +
             f'<p class="warn cannot" hidden>This browser can\'t reach USB boards. Open this page in Chrome, Edge or Firefox on a computer.</p>'
             f'<p class="small can">Only for the {esc(device["name"])}. A different chip is refused, but another board with an <span class="nb">{fw["chip"]}</span> is not.</p></li>')
    e.append(f'<li><h4>Then</h4>{steps(fw["after"])}</li></ol>')
    e.append(TROUBLE)
    rows, seen = "", set()
    for o in options:
        for n, at, s, h in o["files"]:
            if (n, o["version"]) not in seen:
                seen.add((n, o["version"]))
                rows += f'<tr><td>{hex(at)}</td><td><a href="{esc(o["folder"])}/{esc(n)}" download>{esc(n)}</a></td><td>{size(s)}</td><td><code title="{h}">{h[:12]}</code></td></tr>'
    e.append(f'<details><summary>Files for esptool</summary><div class="scroll"><table><tr><th>Address</th><th>File</th><th>Size</th><th>SHA-256</th></tr>{rows}</table></div></details>')
    if links:
        e.append(f'<h3 class="more">{esc(fw["downloads_title"])}</h3><p>{esc(fw["downloads_note"])}</p><div class="links">'
                 + "".join(f'<a class="get" href="{esc(a["browser_download_url"])}">{esc(l)} <span>{size(a["size"])}</span></a>' for l, a in links) + "</div>")
    e.append("</article>")
    return "".join(e)


TROUBLE = """<details><summary>It didn't work</summary><dl>
<dt>My board isn't in the list of ports</dt><dd>Try another cable, since many only charge. Then hold BOOT (G0 on a Cardputer) while you plug the board in.</dd>
<dt>"Failed to initialize"</dt><dd>Hold BOOT, press and release RESET, let go of BOOT, and flash again. Close any other program that uses the port.</dd>
<dt>The screen stays dark</dt><dd>Press RESET, or unplug the board and plug it back in.</dd>
<dt>It stopped halfway</dt><dd>Nothing is broken for good. Put the board in download mode as above and flash again.</dd></dl></details>"""


# ---------------------------------------------------------------- Cardputer Zero packages

def zero_section():
    z = CAT["zero"]
    readme = raw(z["repo"], "README.md").decode()
    sums = dict(reversed(l.split()) for l in raw(z["repo"], "dist/SHA256SUMS").decode().splitlines() if l.strip())
    blurbs = {m[1]: re.sub(r"\[([^]]+)\]\([^)]*\)|`", r"\1", m[2]).strip()
              for m in re.finditer(r"^\| \*\*(.+?)\*\* \| (.+?) \| \[", readme, re.M)}
    installs = {m[4]: m for m in re.finditer(r"^\*\*(.+?)\*\* (\S+), (.+?)\n\n```sh\ncurl -fLo /tmp/((?:\w|-)+)\.deb (https://\S+\.deb) && .+\n```", readme, re.M)}
    with concurrent.futures.ThreadPoolExecutor(8) as pool:  # only warms the cache of get()
        list(pool.map(get, [installs[a["pkg"]][5] for g in z["groups"] for a in g["apps"] if a["pkg"] in installs]))
    listed, out = set(z["skip"]), []
    for g in z["groups"]:
        out.append(f'<section class="group" data-group="{g["name"]}"><h3>{g["name"]}</h3><div class="apps">')
        for a in g["apps"]:
            m = installs.get(a["pkg"])
            if not m or m[1] != a["name"]:
                raise SystemExit(f"cardputer-zero-apps README has no install command for {a['pkg']}")
            listed.add(a["pkg"])
            version, status, url = m[2], m[3], m[5]
            if not url.startswith(f"https://raw.githubusercontent.com/{OWNER}/{z['repo']}/"):
                raise SystemExit(f"unexpected download address {url}")
            data = get(url)
            if hashlib.sha256(data).hexdigest() != sums.get(url.rsplit("/", 1)[1]):
                raise SystemExit(f"{url} does not match dist/SHA256SUMS")
            commit = url.split("/")[5]
            command = m[0].split("```sh\n")[1].split("\n")[0]
            img = picture(z["repo"], f"{a['dir']}/screenshots/{a['image']}", "zero-" + a["pkg"])
            extra = ""
            if "extra" in a:
                x = f"https://github.com/{OWNER}/{z['repo']}/raw/{commit}/dist/{a['extra']['file']}"
                xdata = get(x)
                if hashlib.sha256(xdata).hexdigest() != sums.get(a["extra"]["file"]):
                    raise SystemExit(f"{x} does not match dist/SHA256SUMS")
                extra = f'<a class="get" href="{x}">{esc(a["extra"]["label"])} <span>{size(len(xdata))}</span></a>'
            store = {"also in the store": "In the store", "only here": "Only here"}.get(status, status[0].upper() + status[1:])
            out.append(f'<article class="app"><img {img} alt="{esc(a["name"])} on the Cardputer Zero" loading="lazy"><div class="about"><h4>{esc(a["name"])} <span>{esc(version)}</span></h4>'
                       f'<p>{esc(blurbs.get(a["name"], ""))}</p></div><p class="small">{esc(store)}. <a href="https://github.com/{OWNER}/{z["repo"]}/tree/HEAD/{a["dir"]}#readme">Manual<span class="vh"> for {esc(a["name"])}</span></a></p>'
                       f'<div class="links"><button class="copy" data-copy="{esc(command)}">Copy command<span class="vh"> for {esc(a["name"])}</span></button><a class="get" href="{esc(url)}">.deb <span>{size(len(data))}</span></a>{extra}</div></article>')
        out.append("</div></section>")
    for pkg in installs.keys() - listed:
        print(f"::warning::{pkg} is in the cardputer-zero-apps README but not in catalog.json, so the site doesn't list it")
    count = sum(len(g["apps"]) for g in z["groups"])
    chips = "".join(f'<label><input type="radio" name="group" value="{v}"{" checked" if not v else ""}><span>{l}</span></label>' for v, l in [("", "All")] + [(g["name"], g["name"]) for g in z["groups"]])
    how = ("<ol class=\"steps\"><li><h4>Copy an app's command</h4><p>Press <b>Copy command</b> on the app you want.</p></li>"
           "<li><h4>Paste it on the Cardputer Zero</h4><p>Open a terminal on the Zero, or connect to it with SSH, and paste. The same command updates an older version.</p></li>"
           "<li><h4>Open the app</h4><p>It is now in the Zero's app list. Apps marked \"In the store\" can also be installed from the store app.</p></li></ol>")
    tools = f'<div class="find js-only"><input type="search" id="q" placeholder="Search {count} apps" aria-label="Search the apps"><fieldset><legend class="vh">Kind of app</legend>{chips}</fieldset></div><p id="none" hidden>No app matches. Try another word.</p>'
    return how + tools + "".join(out), count


def remarkable_section():
    r = CAT["remarkable"]
    rel = max((x for x in releases(r["repo"]) if not x["draft"]), key=lambda x: x["published_at"])
    links = "".join(f'<a class="get" href="{esc(a["browser_download_url"])}">{esc(x["label"])} <span>{size(a["size"])}</span></a>'
                    for x in r["assets"] for a in [asset(rel, x["asset"])])
    url = f"https://github.com/{OWNER}/{r['repo']}"
    return (f'<article class="fw"><div class="intro"><div><h3>{esc(r["name"])} <span>{esc(rel["tag_name"].lstrip("v"))}</span></h3><p>{esc(r["text"])}</p></div>'
            f'<img class="shot" {picture(r["repo"], r["image"], "rm2")} alt="Home screen widgets on a reMarkable 2" loading="lazy"></div>'
            f'<p class="warn">Read <a href="{url}#before-you-install">Before you install</a> first: it changes the tablet\'s own software, and the README lists what has and hasn\'t been tested on one.</p>'
            f'<div class="links">{links}</div></article>')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pio", type=pathlib.Path)
    pio = ap.parse_args().pio
    shutil.rmtree(OUT, ignore_errors=True)
    shutil.copytree(ROOT / "site", OUT, ignore=shutil.ignore_patterns("page.html"))
    (OUT / "img").mkdir()
    firmware = [f for f in CAT["firmware"] if pio or f["source"]["kind"] != "pio"]
    zero, count = zero_section()
    tiles, panels = "", ""
    for d in CAT["devices"]:
        mine = [f for f in firmware if f["device"] == d["id"]]
        source = [x for x in CAT["source_only"] if x["device"] == d["id"]]
        body = "".join(firmware_card(f, pio, d) for f in mine)
        what = ", ".join(f["name"] for f in mine)
        verb = "Flash from here" if mine else ""
        if d["id"] == CAT["zero"]["device"]:
            body, what, verb = zero, f"{count} apps", "Install"
        if d["id"] == CAT["remarkable"]["device"]:
            body, what, verb = remarkable_section(), CAT["remarkable"]["name"], "Download"
        if source:
            body += "".join(f'<div class="source"><h3>{esc(x["name"])}</h3><p>{esc(x["why"])}</p><p><a href="https://github.com/{OWNER}/{x["repo"]}">Source on GitHub</a></p></div>' for x in source)
            if not what:
                what, verb = f"{len(source)} apps", "Source only for now"
        if not body:
            continue
        tiles += (f'<li><a class="tile" href="#{d["id"]}"><img src="art/{d["art"]}.svg" alt="" width="160" height="100"><strong>{esc(d["name"])}</strong>'
                  f'<span class="hint">{esc(d["hint"])}</span><span class="what">{esc(what)}</span><span class="verb">{verb}</span></a></li>')
        panels += (f'<section class="panel" id="{d["id"]}" data-title="{esc(d["name"])}"><a class="back js-only" href="#">All devices</a>'
                   f'<div class="device"><img src="art/{d["art"]}.svg" alt="" width="160" height="100"><div><h2 tabindex="-1">{esc(d["name"])}</h2><p>{esc(d["maker"])}. {esc(d["hint"])}.</p></div></div>{body}</section>')
    page = (ROOT / "site" / "page.html").read_text()
    for key, value in {"TILES": tiles, "PANELS": panels, "DATE": time.strftime("%-d %B %Y", time.gmtime()), "OWNER": OWNER}.items():
        page = page.replace("{{" + key + "}}", value)
    assert "{{" not in page
    (OUT / "index.html").write_text(page)
    (OUT / ".nojekyll").touch()
    print(f"built {len(firmware)} firmwares and {count} packages into {OUT}")


main()
