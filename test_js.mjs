import {test} from "node:test"
import assert from "node:assert/strict"
import {verify} from "./docs/batchproof.js"
const goal={run:"r",id:"a",state:"sent",count:1}
test("duplicate IDs, empty batches and unsafe integers fail before reads",async()=>{
  for (const list of [[],[goal,goal],[{...goal,count:2**54}],Array(2)])
    await assert.rejects(verify(list,()=>[]))
})
test("compare scope, types and cardinality",async()=>{
  for (const [rows,issue] of [[[],"missing"],[[goal,goal],"duplicate"],[null,"invalid"],
    [[{...goal,run:"x"}],"wrong_scope"],[[{...goal,count:true}],"conflict"]])
    assert.equal((await verify([goal],()=>rows,{delay:0})).review.a,issue)
})
test("only retry uncertain reads, including special keys",async()=>{
  const b={...goal,id:"__proto__"}
  let n=0
  const report=await verify([goal,b],async(_,id)=>{
    if(id==="a") return [goal]
    if(++n===1) throw Error("unreachable")
    return [n===2 ? {...b,state:"pending"} : b]
  },{delay:0})
  assert.equal(report.status,"VERIFIED")
  assert.deepEqual(report.history.a,["verified"])
  assert.deepEqual(report.history[b.id],["unavailable","pending","verified"])
})
