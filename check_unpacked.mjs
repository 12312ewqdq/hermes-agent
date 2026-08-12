// check_unpacked.mjs — 决定性一致性校验
// 1. 列出 app.asar 中所有 unpacked 候选条目（dist/**、*.node、prebuilds、node-pty、get-windows）
// 2. 验证 app.asar.unpacked/ 磁盘镜像是否完整
// 3. 判定 native deps 在 asar 内的路径（决定镜像布局）
import { createRequire } from 'node:module'
import { existsSync } from 'node:fs'
import { join } from 'node:path'

const require = createRequire(import.meta.url)
const asar = require('C:/Users/MR/.hermes/hermes-agent/node_modules/@electron/asar')

const asarPath = 'C:/Users/MR/.hermes/hermes-agent/apps/desktop/release/win-unpacked/resources/app.asar'
const unpackedRoot = 'C:/Users/MR/.hermes/hermes-agent/apps/desktop/release/win-unpacked/resources/app.asar.unpacked'

const files = asar.listPackage(asarPath)
console.log('asar total entries:', files.length)

// 1) 所有与 native/unpacked 相关的条目
const native = files.filter(p =>
  p.includes('.node') ||
  p.includes('prebuilds') ||
  p.includes('node-pty') ||
  p.includes('get-windows') ||
  p.includes('node-gyp-build') ||
  p.includes('conpty')
)
console.log('\n=== native/unpacked 相关条目 (' + native.length + ') ===')
native.forEach(p => console.log(' ', p))

// 2) asar 内 dist/ 条目是否包含 electron-main / preload
const distMain = files.filter(p => p.includes('electron-main') || p.includes('electron-preload'))
console.log('\n=== electron-main/preload 在 asar 内 ===')
console.log(distMain.length ? distMain.join('\n') : '(none — 预期为 0，因为 dist/** 全部 asarUnpack 到磁盘)')

// 3) 磁盘镜像完整性：asar 中标记为 unpacked 的条目逐个检查
//    判断依据：asarUnpack 规则 = dist/**, **/*.node, **/prebuilds/**
const isUnpacked = p =>
  p.startsWith('/dist/') || p.includes('\\dist\\') ||
  p.endsWith('.node') || p.includes('/prebuilds/') || p.includes('\\prebuilds\\')

const candidates = files.filter(isUnpacked)
console.log('\n=== unpacked 候选条目: ' + candidates.length + ' ===')
let missing = []
let checked = 0
for (const p of candidates) {
  const diskRel = p.replace(/^[\\/]+/, '').replace(/\\/g, '/')
  const disk = join(unpackedRoot, diskRel)
  checked++
  if (!existsSync(disk)) missing.push(diskRel)
}
console.log('checked:', checked, '| missing on disk:', missing.length)
if (missing.length) {
  console.log('--- MISSING ---')
  missing.slice(0, 60).forEach(m => console.log('  MISSING:', m))
} else {
  console.log('ALL unpacked entries present ✓')
}

// 4) 判定 native deps 在 asar 内的根路径（决定镜像布局）
const nodePtyEntries = files.filter(p => p.includes('node-pty'))
console.log('\n=== node-pty 在 asar 内的路径 ===')
if (nodePtyEntries.length === 0) {
  console.log('node-pty 完全不在 asar 内 (external) — 镜像在 unpacked/node_modules/ 或 dist/node_modules/')
} else {
  nodePtyEntries.slice(0, 10).forEach(p => console.log(' ', p))
}

// 5) get-windows stub 在 asar 内的路径
const gw = files.filter(p => p.includes('get-windows'))
console.log('\n=== get-windows 在 asar 内的条目 (stub) ===')
gw.slice(0, 15).forEach(p => console.log(' ', p))
console.log('get-windows total in asar:', gw.length)
