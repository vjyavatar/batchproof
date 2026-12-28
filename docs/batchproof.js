// Use JSON records and an independent, read-only data source.
function valid(row) {
  return row && typeof row === "object" && !Array.isArray(row) &&
    ["id","run","state"].every(k => Object.hasOwn(row,k) &&
      typeof row[k] === "string" && row[k].trim()) &&
    Object.values(row).every(v => ["string","boolean"].includes(typeof v) || Number.isSafeInteger(v))
}

function compare(goal, rows) {
  if (!Array.isArray(rows)) return "invalid"
  if (!rows.length) return "missing"
  if (rows.length > 1) return "duplicate"
  const row = rows[0]
  if (!valid(row)) return "invalid"
  if (row.run !== goal.run || row.id !== goal.id) return "wrong_scope"
  if (row.state === "pending") return "pending"
  if (Object.keys(goal).some(k => k !== "state" &&
    (!Object.hasOwn(row,k) || row[k] !== goal[k]))) return "conflict"
  if (goal.state === row.state) return "verified"
  return "conflict"
}

export async function verify(goals, read, {rounds=3, delay=100, finalSnapshot}={}) {
  if (!Array.isArray(goals) || !goals.length || !Number.isInteger(rounds) ||
      rounds < 1 || rounds > 10 || !Number.isFinite(delay) || delay < 0 || delay > 60000)
    throw new TypeError("Invalid manifest or retry limits")
  const history = Object.create(null), review = Object.create(null)
  let queue = []
  for (const goal of goals) {
    if (!valid(goal) || goal.state === "pending" || goal.run !== goals[0].run ||
        Object.hasOwn(history,goal.id)) throw new TypeError("Invalid or duplicate target")
    history[goal.id] = []
    queue.push({...goal})
  }
  const targets = queue.slice()
  const total = queue.length
  for (let i=0; i<rounds && queue.length; i++) {
    if (i && delay) await new Promise(resolve => setTimeout(resolve, delay * 2**Math.min(i-1,3)))
    const next = []
    for (const goal of queue) {
      let result
      try { result = compare(goal, await read(goal.run, goal.id)) }
      catch { result = "unavailable" }
      history[goal.id].push(result)
      if (result === "verified") delete review[goal.id]
      else review[goal.id] = result
      if (["missing","pending","unavailable"].includes(result)) next.push(goal)
    }
    queue = next
  }
  if (finalSnapshot !== undefined && !Object.keys(review).length) {
    let checks
    try {
      const rows = await finalSnapshot(targets[0].run, targets.map(t=>t.id))
      if (!(rows instanceof Map) || rows.size !== total || targets.some(t=>!rows.has(t.id)))
        throw new Error("Incomplete snapshot")
      checks = targets.map(t=>compare(t,rows.get(t.id)))
    } catch { checks = targets.map(()=>"unavailable") }
    targets.forEach(({id},i)=>{
      history[id].push(checks[i])
      if (checks[i] !== "verified") review[id]=checks[i]
    })
  }
  const verified = total - Object.keys(review).length
  return {status:verified === total ? "VERIFIED":"REVIEW", total, verified, review, history}
}
