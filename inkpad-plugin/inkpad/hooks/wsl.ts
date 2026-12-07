// 只换当前发行版的路径；别的 UNC 共享没有对应的 WSL 挂载点。
export function toWindows(path: string, distro: string): string {
  if (!distro || !path.startsWith('/') || path.startsWith('//')) return path
  const drive = /^\/mnt\/([a-zA-Z])(?:\/(.*))?$/.exec(path)
  if (drive) return drive[1]!.toUpperCase() + ':\\' + (drive[2] || '').replace(/\//g, '\\')
  return '\\\\wsl.localhost\\' + distro + path.replace(/\//g, '\\')
}

export function toWsl(path: string, distro: string): string {
  if (!distro) return path
  const drive = /^([a-z]):[\\/](.*)$/i.exec(path)
  if (drive) return '/mnt/' + drive[1]!.toLowerCase() + '/' + drive[2]!.replace(/\\/g, '/')
  const unc = /^\\\\(?:wsl\.localhost|wsl\$)\\([^\\]+)(\\.*)?$/i.exec(path)
  if (unc && unc[1]!.toLowerCase() === distro.toLowerCase()) return (unc[2] || '/').replace(/\\/g, '/')
  return path
}

export function translateText(text: string, dataDir: string, distro: string): string {
  if (!dataDir || !distro) return text
  const prefix = dataDir.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const path = new RegExp(prefix + String.raw`\\[^\s"'<>|*?，。；、）」】：“”‘’]+`, 'gi')
  return text.replace(path, match => toWsl(match, distro))
}

export function translateReply(value: unknown, dataDir: string, distro: string, prose = false): unknown {
  if (typeof value === 'string') {
    // 文件名允许空格和中文标点；正文也可能以文件名开头，后半句和公式不能当作文件名。
    const sentence = prose && /[，。；、）」】：“”‘’]|\.\w+\s+\S|\\[a-z]+\{/i.test(value)
    if (!sentence && /^(?:[a-z]:[\\/]|\\\\)[^"<>|*?:\x00-\x1f]*$/i.test(value)) return toWsl(value, distro)
    return translateText(value, dataDir, distro)
  }
  if (Array.isArray(value)) return value.map(item => translateReply(item, dataDir, distro, prose))
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [
      key, translateReply(item, dataDir, distro, ['text', 'error', 'notes', 'protocol', 'remind', 'updated'].includes(key)),
    ]))
  }
  return value
}

// /proc/net/route 里的网关按小端序写；有多条默认路由时，内核优先用 metric 小的。
export function routeGateway(table: string): string {
  let best = Infinity
  let gateway = ''
  for (const line of table.trim().split('\n')) {
    const [, dest, hex = '', flags = '', , , metric, mask] = line.trim().split(/\s+/)
    if (dest !== '00000000' || mask !== '00000000' || (parseInt(flags, 16) & 3) !== 3 ||
        !/^[0-9a-f]{8}$/i.test(hex) || hex === '00000000' || !(Number(metric) < best)) continue
    best = Number(metric)
    gateway = hex.match(/../g)!.reverse().map(b => parseInt(b, 16)).join('.')
  }
  return gateway
}
