# Third-party notices

Code from other projects that Alloc ships or installs for the price relay, and its licence.
The Python packages are listed in `requirements.txt`; the fonts in
`app/static/fonts` keep their own licence file there.

## libcurl.js 0.7.5

- Licence: LGPL-3.0-or-later (`LICENSE` in the package is the LGPL version 3).
- Source: https://github.com/ading2210/libcurl.js/tree/2b6cff872414dd248437a9a9fe5cf84d62ecd64c
  (the commit the npm release was published from)
- How we ship it: served to the browser as separate, unmodified files from the npm package
  (`web/net/libcurl.mjs`, `web/net/libcurl.wasm`), with its licence beside them and
  this source link. SHA-256:

  ```
  8ff1f9b4e722086308569613acb2817e763f730e53fd7712cf2bb1868f731eaf  web/net/libcurl.mjs
  6a7d769e903e65d93d0f6103fd4632a11368d3ab1868aa3d0abcef47a117030a  web/net/libcurl.wasm
  a5681bf9b05db14d86776930017c647ad9e6e56ff6bbcfdf21e5848288dfaf1b  web/net/LICENSE
  ```

Built into those files:

| Component | Version | Licence | Source |
|---|---|---|---|
| curl (libcurl) | 8.23.0-DEV | curl licence | https://curl.se/docs/copyright.html |
| Mbed TLS | 3.6.7 | Apache-2.0 | https://github.com/Mbed-TLS/mbedtls |
| nghttp2 | 1.70.0 | MIT | https://github.com/nghttp2/nghttp2 |
| Brotli | 1.2.0 | MIT | https://github.com/google/brotli |
| cJSON | not reported | MIT | https://github.com/DaveGamble/cJSON |
| zlib | not reported | zlib | https://www.zlib.net/zlib_license.html |
| wisp-client-js | 1.1.1 | LGPL-3.0-or-later | https://github.com/MercuryWorkshop/wisp-client-js/tree/455b9186bfbd0915ed7082c9d356af2157ab014f |
| Mozilla CA certificates | as of the release | [MPL-2.0](https://www.mozilla.org/MPL/2.0/) | https://curl.se/docs/caextract.html |

The component list and licences are the package's own (the notice inside `libcurl.mjs`);
versions are what `libcurl.version` reports. wisp-client-js and the CA bundle come from
the package's README and repository. The build also includes Emscripten's runtime (MIT).

Their licence and copyright texts ship in `web/net/LICENSES-bundled.txt`. The GPL-3.0 text,
which the LGPL-3.0 builds on, is `web/net/COPYING.GPL-3.0` (also covers wisp-js below).

## @mercuryworkshop/wisp-js 0.5.4

- Licence: LGPL-3.0-or-later (`LICENSE` in the package is the LGPL version 3).
- Source: https://github.com/MercuryWorkshop/wisp-js/tree/v0.5.4
- How we ship it: used by the relay server only (`relay/`), installed from npm as separate,
  unmodified files. Not sent to the browser.
- It installs, each under the MIT licence: `ws`, `ipaddr.js`, `commander`, `bufferutil`
  (with `node-gyp-build`).
