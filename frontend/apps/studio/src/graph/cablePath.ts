// All cables run from an output facing right to an input facing left.
// Only the two port positions determine the curve, even during a reverse drag.
export function cablePath(x: number, y: number, a: number, b: number) {
  const dx = a - x,
    dy = b - y
  const lead = 160 * Math.tanh((0.44 * Math.abs(dx)) / 160) + 24 * Math.tanh((0.13 * Math.abs(dy)) / 24)
  if (dx >= 0) return `M${x} ${y} C${x + lead} ${y} ${a - lead} ${b} ${a} ${b}`

  // A horizontal reversed cubic would double back on itself. Split it at
  // t=.5 and gently lift the middle, preserving both endpoint tangents
  // and equal first derivatives at the join. No detour or height threshold.
  const span = -dx
  const lift = (114 * Math.tanh(span / 330)) / (1 + (dy / (span * 0.18 + 1)) ** 2)
  const midY = y + dy / 2 - lift
  const q = (dx + lead) / 4
  return `M${x} ${y} C${x + lead / 2} ${y} ${x + q} ${y + dy / 4 - lift} ${x + dx / 2} ${midY} C${a - q} ${b - dy / 4 - lift} ${a - lead / 2} ${b} ${a} ${b}`
}
