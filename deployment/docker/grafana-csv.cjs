// Repackage only the CSV module of the pinned Grafana 13.2.8 Webpack entry.
// The final image serves the new content address, manifest integrity and matching source map.
const assert = require('node:assert/strict')
const { createHash } = require('node:crypto')
const { readFileSync, writeFileSync } = require('node:fs')
const { join } = require('node:path')
const { decode, encode } = require('@jridgewell/sourcemap-codec')

const [input, packageDir, output] = process.argv.slice(2)
const digest = (data) => createHash('sha256').update(data).digest('hex')
const integrity = (data) => ['sha384', 'sha512']
  .map(algorithm => algorithm + '-' + createHash(algorithm).update(data).digest('base64')).join(' ')

function read(path, expected) {
  const data = readFileSync(path)
  assert.equal(digest(data), expected, path)
  return data.toString('utf8')
}

const original = '6026.a4f4422139da1648ec9b.js'
const bundle = read(join(input, original), '7635b61d0f27658f3940524aae5964676331dfdf5f2e8d574f98fe2473155416')
const map = JSON.parse(read(join(input, original + '.map'), 'dce499523e2235ebc32fa280a5f3bb47da757e1bb0eec83dba7151d23fcd0c85'))
const manifest = read(join(input, 'assets-manifest.json'), 'fb01520fa5234bfbd26bd50b0d5dfd82c7cb77d67a3f441c35512a100ad975f6')
const csv = read(join(packageDir, 'papaparse.min.js'), 'e032656b2c709e9a756d5be817da9885d58b2313c43d432c414eb8534a752685')
const oldIntegrity = JSON.parse(manifest)[original].integrity
assert.equal(integrity(bundle), oldIntegrity)
const index = map.sources.findIndex(path => path.endsWith('/papaparse/papaparse.min.js'))
assert.equal(digest(map.sourcesContent[index]), 'ac889c7a0c70f5bdec910e93c519daad741c2cf12ee3017737e4d5d1b768a14d')

// Keep the neighboring factories and their column mappings. Map the new UMD input
// line for line and select its CommonJS export even on pages with an AMD loader.
const lines = bundle.split('\n')
const mappings = decode(map.mappings)
const first = mappings.findIndex(row => row.some(segment => segment[1] === index))
const last = mappings.findLastIndex(row => row.some(segment => segment[1] === index))
const start = lines[first].indexOf('20859(fe,C){')
const end = lines[last].indexOf('},34623(fe,C,t){')
assert(start >= 0 && end >= 0)
const prefix = lines[first].slice(0, start) + '20859(module,exports){const define=undefined;'
const suffix = lines[last].slice(end)
const csvLines = csv.split('\n')
lines.splice(first, last - first + 1, prefix, ...csvLines, suffix)
mappings.splice(first, last - first + 1,
  [...mappings[first].filter(([column]) => column < start), [start]],
  ...csvLines.map((_, row) => [[0, index, row, 0]]),
  mappings[last].filter(([column]) => column >= end).map(([column, ...rest]) => [column - end, ...rest]))
map.sourcesContent[index] = csv
map.mappings = encode(mappings)

const body = lines.join('\n')
const name = '6026.' + digest(body).slice(0, 20) + '.js'
const built = body.replace(original + '.map', name + '.map')
map.file = name
const assets = manifest.replaceAll(original, name).replace(oldIntegrity, integrity(built))
assert(JSON.parse(assets).entrypoints.app.assets.js.includes('public/build/' + name))
// Exercise the production factory as loaded by Webpack, including quoted fields and Unicode.
const { runInNewContext } = require('node:vm')
const self = {}
runInNewContext(built, { self })
const [[chunks, factories]] = self.webpackChunkgrafana
assert.deepEqual(Array.from(chunks), [6026])
const csvModule = { exports: {} }
factories[20859](csvModule, csvModule.exports)
const rows = [['name', 'description'], ['研究', 'a, "b"\nline two']]
const result = csvModule.exports.parse('name,description\r\n研究,"a, ""b""\nline two"')
assert.equal(result.errors.length, 0)
assert.equal(JSON.stringify(result.data), JSON.stringify(rows))
assert.equal(csvModule.exports.unparse(rows), 'name,description\r\n研究,"a, ""b""\nline two"')

writeFileSync(join(output, name), built)
writeFileSync(join(output, name + '.map'), JSON.stringify(map))
writeFileSync(join(output, 'assets-manifest.json'), assets)
