# three.js (vendored)

`three.office.min.js` is three.js r187 (MIT, see LICENSE), tree-shaken to the
classes the 3D office uses and minified into one file, so the page needs no
bundler or internet access. To rebuild: copy `entry.js` (the export list in
`frontend/js/features/office3d.js`'s header comment) next to an `npm i three`
and run `esbuild entry.js --bundle --minify --format=esm --legal-comments=none`.
