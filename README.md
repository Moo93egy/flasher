# MOO's apps and firmware

The site at https://moo93egy.github.io/flasher/: flashes ESP32 boards from the browser over USB and links the downloads
for the Cardputer Zero, StamPLC and reMarkable 2.

## How it stays current

A GitHub Action builds the site on every push and once a day. It takes

- firmware from the newest full release of each repository, copied into the site because browsers may not read GitHub's
  release files from another site,
- CardPing Multi and PC CPU Display from their source, at the commit named in `catalog.json`, because they have no release,
- Cardputer Zero apps from the install commands in the `cardputer-zero-apps` README, checked against `dist/SHA256SUMS`.

`tools/images.py` checks every firmware before it goes online: chip type, flash size, addresses against the partition
table inside the image, and that partitions the page promises to keep are not written. If a check fails, the build stops
and the old site stays.

## Adding or changing an app

Edit `catalog.json`. `devices` are the tiles on the first page, in order; every app names its `device`, and `site/art` has
the drawings. A device with several apps shows them under each other. Only what is listed there appears; the build warns about packages in the `cardputer-zero-apps`
README that are missing here (`skip` silences that). For the Sticky, set `tested_version` after trying a release on the
device: until then the page offers the tested version beside the newest.

## Building it here

```sh
pip install -r tools/requirements.txt
python tools/test_images.py
tools/build_pio.sh pio-out          # optional, needs the PlatformIO registry
python tools/build.py --pio pio-out # or without --pio
python -m http.server -d _site      # http://localhost:8000
```

## Licence

MIT. `site/ewt` is [ESP Web Tools](https://github.com/esphome/esp-web-tools) 10.5.2 (Apache 2.0), `site/fonts` is Barlow
(OFL 1.1). The apps keep the licences of their own repositories.
