export function bytes(n: number | null | undefined, digits = 1): string {
  if (n == null || !isFinite(n)) return '—'
  if (n < 1024) return `${n} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let v = n / 1024
  let i = 0
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024
    i++
  }
  return `${v.toFixed(v >= 100 ? 0 : digits)} ${units[i]}`
}

export function num(n: number | null | undefined): string {
  if (n == null) return '—'
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)}B`
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)}M`
  if (n >= 1e3) return `${(n / 1e3).toFixed(1)}k`
  return String(n)
}

export function duration(s: number | null | undefined): string {
  if (s == null || !isFinite(s)) return '—'
  if (s < 60) return `${Math.round(s)}s`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m}m ${Math.round(s % 60)}s`
  return `${Math.floor(m / 60)}h ${m % 60}m`
}

export function ago(iso: string | number | null | undefined): string {
  if (!iso) return '—'
  const t = typeof iso === 'number' ? iso * 1000 : Date.parse(iso)
  const s = (Date.now() - t) / 1000
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)}m ago`
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`
  if (s < 86400 * 60) return `${Math.floor(s / 86400)}d ago`
  return new Date(t).toLocaleDateString()
}

export function time(ts: number): string {
  return new Date(ts * 1000).toLocaleTimeString()
}

export function quantLabel(q: { bits: number | null; mixed: boolean; kind: string; group_size?: number | null } | null): string {
  if (!q) return ''
  if (q.mixed) return `mixed ~${q.bits}bit`
  return q.kind === 'mlx' ? `${q.bits}bit g${q.group_size ?? '?'}` : `${q.kind}${q.bits ? ` ${q.bits}bit` : ''}`
}

export function shortPath(p: string, keep = 2): string {
  const parts = p.split('/').filter(Boolean)
  if (parts.length <= keep) return p
  return '…/' + parts.slice(-keep).join('/')
}
