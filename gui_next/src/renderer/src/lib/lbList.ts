/**
 * Parse a pasted list of LB numbers, line by line (close to parse_lb_list
 * in backend/proton_bundle.py).
 *
 * A line with an "LB" marker ("LB-01234", "lb3286", "… Perugia [Spot] LB 15843")
 * yields those LBs and nothing else, so a date on it is never read as an LB. A
 * line without one counts only if it holds nothing but bare numbers. In a plain
 * comma list ("LB-18, LB-42, 1001") all numbers count. Every other line is
 * returned in `ignored`.
 */
export function parseLbList(text: string): { lbs: number[]; ignored: string[] } {
  const lbs = new Set<number>()
  const ignored: string[] = []
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim()
    if (!line) continue
    let nums = [...line.matchAll(/(?<![A-Za-z])LB[-_ ]?0*(\d{1,5})(?!\d)/gi)].map(m => Number(m[1]))
    // "LB-18, LB-42, 1001": in a plain comma list the "LB" carries on
    const items = line.split(/[,;]/).map(s => s.trim()).filter(Boolean)
    if (nums.length && items.every(s => /^(LB[-_ ]?)?\d{1,5}$/i.test(s))) {
      nums = items.map(s => Number(s.replace(/\D/g, '')))
    } else if (!nums.length) {
      const tokens = line.split(/[\s,;]+/).filter(Boolean)
      if (tokens.every(tok => /^0*\d{1,5}$/.test(tok))) nums = tokens.map(Number)
    }
    nums = nums.filter(n => n > 0)
    if (!nums.length) ignored.push(line)
    nums.forEach(n => lbs.add(n))
  }
  return { lbs: [...lbs], ignored }
}
