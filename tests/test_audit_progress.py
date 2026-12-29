"""Contract probes for page coverage; not EDA measurements."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from hardwareci import pcb


@pytest.mark.parametrize(
    "item",
    [
        {"phase": "sheet", "done": True, "total": 2},
        {"phase": "sheet", "done": 3, "total": 2},
        {"phase": "sheet", "done": 0, "total": 0},
        {"phase": "PASS"},
        {"phase": "sheet"},
        {},
        None,
    ],
)
def test_progress_cannot_supply_a_verdict(tmp_path, item):
    path = tmp_path / "stage.json"
    assert pcb._phase(path) is None
    path.write_text(json.dumps(item), "utf-8")
    assert pcb._phase(path) is None
    path.write_text('{"phase": "drc"', "utf-8")
    assert pcb._phase(path) is None
    path.write_text('{"phase":"sheet","done":3,"total":35}', "utf-8")
    assert "3 / 35" in pcb._phase(path)


def test_pcb_first_progress_is_provisional_and_suppresses_invalid_counts(tmp_path):
    path = tmp_path / "progress.json"
    phase = {"phase": "sheet", "done": 1, "total": 4}
    for gate, rats in [(True, 0), (False, 24), (True, 9), (False, -1), (0, 17)]:
        observed = {"gate": gate, "ratlines": rats}
        path.write_text(json.dumps({**phase, "observed": observed}), "utf-8")
        label = pcb._phase(path)
        assert "1 / 4" in label and "通过" not in label
        assert ("待核验" in label) == (type(gate) is bool and rats in {0, 24})


@pytest.mark.skipif(not shutil.which("node"), reason="requires Node.js")
def test_read_bridge_checks_every_sheet_and_global_identity_before_netlist():
    # Execute only the schematic part of the checked-in bridge against a small API double.
    folder = Path(pcb.__file__).parent / "adapters"
    code = (
        (folder / "pcb_read.js").read_text("utf-8").split("await openDoc(pcb.uuid)")[0]
    )
    probe = r"""
const assert = require("node:assert/strict");
const source = require("node:fs").readFileSync(0,"utf8");
const AsyncFunction = (async function(){}).constructor;
const call = new AsyncFunction("eda","pcb","options","openDoc",source + "\nreturn {schematic,schError};");
async function run(fault) {
  let active, syncs=0, reads=0, checks=0, opened=[];
  const pages=["a","b"].map(uuid=>({uuid,name:uuid,parentSchematicUuid:"s"}));
  const chip={getState_UniqueId:()=>"ic",getState_Designator:()=>"U1"};
  const eda={
    dmt_Board:{getAllBoardsInfo:()=>[{pcb:{uuid:"pcb"},schematic:{uuid:"s",page:pages}}]},
    dmt_Schematic:{getAllSchematicPagesInfo:()=>fault==="missing"?pages.slice(1):pages},
    dmt_SelectControl:{getCurrentDocumentInfo:()=>({uuid:fault==="wrong"?"a":active})},
    sch_Document:{waitForAllDocsConsistent:()=>{++syncs;return {ok:true,timeout:fault==="timeout"}}},
    sch_PrimitiveComponent:{getAll:(_,all)=>all && fault!=="changed"?[chip,chip]:[chip]},
    sch_Netlist:{getNetlist:()=>{assert.equal(syncs,1);++reads;return '{"components":{"ic":{}}}'}},
    sch_Drc:{check:()=>{++checks;return []}},
    sys_FileSystem:{saveFileToFileSystem:()=>{throw Error("telemetry unavailable")}}
  };
  const result=await call(eda,{uuid:"pcb"},{progressPath:"local"},id=>{active=id;opened.push(id)});
  if (fault) {
    assert.equal(result.schematic,null);assert(result.schError);assert.equal(reads,0);assert.equal(checks,0);
  } else {
    assert.deepEqual(opened,["a","b"]);assert.equal(result.schError,null);assert.equal(syncs,1);
    assert.equal(reads,1);assert.equal(checks,1);assert.equal(result.schematic.sheets.length,2);
  }
}
(async()=>{for (const fault of ["","missing","wrong","changed","timeout"]) await run(fault)})()
  .catch(e=>{console.error(e);process.exitCode=1});
"""
    subprocess.run(
        ["node", "-e", probe], input=code, encoding="utf8", timeout=15, check=True
    )
