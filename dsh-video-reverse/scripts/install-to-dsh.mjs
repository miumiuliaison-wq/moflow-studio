/**
 * Safe installer / uninstaller for dsh-video-reverse into DeepSeek Harness desktop profile.
 * - Backs up profiles/desktop/package.json before modifying
 * - Creates directory junctions (Windows-safe, zero admin required) at:
 *     $DSH_HOME/plugins/dsh-video-reverse -> d:\末流\dsh-video-reverse
 *     $DSH_HOME/profiles/desktop/node_modules/dsh-video-reverse -> d:\末流\dsh-video-reverse
 * - Registers "dsh-video-reverse" in dependencies & dsh.profile.bundles
 * - Syncs bundled SKILL.md into $DSH_HOME/skills/video-prompt-reverse/SKILL.md
 */
import { copyFileSync, existsSync, lstatSync, mkdirSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { syncBundledSkills } from '../lib/index.js'

const PLUGIN_NAME = 'dsh-video-reverse'
const PKG_ROOT = resolve(fileURLToPath(new URL('..', import.meta.url)))
const DSH_HOME = process.env.DSH_HOME || join(homedir(), '.dsh')
const PROFILE_DIR = join(DSH_HOME, 'profiles', 'desktop')
const PROFILE_PKG = join(PROFILE_DIR, 'package.json')
const PLUGINS_LINK = join(DSH_HOME, 'plugins', PLUGIN_NAME)
const NODE_MOD_LINK = join(PROFILE_DIR, 'node_modules', PLUGIN_NAME)

const uninstall = process.argv.includes('--uninstall')

function timestamp() {
  const d = new Date()
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`
}

function ensureJunction(linkPath, targetPath) {
  mkdirSync(resolve(linkPath, '..'), { recursive: true })
  if (existsSync(linkPath)) {
    const st = lstatSync(linkPath)
    if (st.isSymbolicLink()) rmSync(linkPath, { recursive: true, force: true })
    else rmSync(linkPath, { recursive: true, force: true })
  }
  symlinkSync(targetPath, linkPath, 'junction')
}

function removeIfExists(p) {
  if (existsSync(p)) rmSync(p, { recursive: true, force: true })
}

if (!existsSync(PROFILE_PKG)) {
  console.error(`未找到 DSH desktop profile 配置：${PROFILE_PKG}`)
  process.exit(1)
}

const backupPath = `${PROFILE_PKG}.before-${PLUGIN_NAME}-${timestamp()}.bak`
copyFileSync(PROFILE_PKG, backupPath)
const pkg = JSON.parse(readFileSync(PROFILE_PKG, 'utf8'))
pkg.dependencies = pkg.dependencies || {}
pkg.dsh = pkg.dsh || {}
pkg.dsh.profile = pkg.dsh.profile || {}
pkg.dsh.profile.bundles = Array.isArray(pkg.dsh.profile.bundles) ? pkg.dsh.profile.bundles : []

if (uninstall) {
  delete pkg.dependencies[PLUGIN_NAME]
  pkg.dsh.profile.bundles = pkg.dsh.profile.bundles.filter((b) => b !== PLUGIN_NAME)
  writeFileSync(PROFILE_PKG, JSON.stringify(pkg, null, 2) + '\n', 'utf8')
  removeIfExists(NODE_MOD_LINK)
  removeIfExists(PLUGINS_LINK)
  removeIfExists(join(DSH_HOME, 'skills', 'video-prompt-reverse'))
  console.log(JSON.stringify({ ok: true, action: 'uninstall', backupPath }, null, 2))
} else {
  ensureJunction(PLUGINS_LINK, PKG_ROOT)
  ensureJunction(NODE_MOD_LINK, PKG_ROOT)
  pkg.dependencies[PLUGIN_NAME] = `file:../../plugins/${PLUGIN_NAME}`
  if (!pkg.dsh.profile.bundles.includes(PLUGIN_NAME)) {
    pkg.dsh.profile.bundles.push(PLUGIN_NAME)
  }
  writeFileSync(PROFILE_PKG, JSON.stringify(pkg, null, 2) + '\n', 'utf8')
  const syncedSkills = syncBundledSkills()
  console.log(JSON.stringify({
    ok: true,
    action: 'install',
    pluginRoot: PKG_ROOT,
    profilePackageJson: PROFILE_PKG,
    backupPath,
    syncedSkills,
    nextStep: '请重启 DeepSeek Harness 桌面端以加载 dsh-video-reverse 插件。',
  }, null, 2))
}
