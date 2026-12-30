import Soleana

open Soleana

private def checkCode (name : String) (observed expected : UInt64) : IO Unit := do
  unless observed == expected do
    throw (IO.userError s!"{name} gave {observed}, expected {expected}")
  IO.eprintln s!"PASS  {name} rejected with Core {observed}"

def main : IO Unit := do
  IO.println "quantity,exit_mark,updates,initial_margin_e6,locked_each_e6,ann_e6,bob_e6"
  let mut count := 0
  for size in ([1, 3, 5, 7] : List Nat) do
    for mark in ([90, 95, 100, 105, 110] : List Nat) do
      let qty := size.toUInt64 * unitQ
      let target := mark.toUInt64 * unitQ
      match roundTrip qty target with
      | .error e => throw (IO.userError s!"{size} at {mark} failed with {e}")
      | .ok r =>
        -- Compare to an independent closed-form result for this limited fixture.
        let expected : Receipt :=
          ⟨(100 + size * mark - size * 100) * 1000000,
           (100 + size * 100 - size * mark) * 1000000⟩
        unless accept deposited (.ok r.receipt) expected &&
            r.initialMargin == size * 10000000 && r.locked == size * 5000000 do
          throw (IO.userError s!"unexpected result for {size} at {mark}")
        IO.println s!"{size},{mark},{r.updates},{r.initialMargin},{r.locked},{r.receipt.ann},{r.receipt.bob}"
        count := count + 1
  IO.eprintln s!"PASS  {count} flat closes, margins and exact balances"
  checkCode "one-step oracle jump" (errorOf (jump 102)) 104
  checkCode "same-slot price update" (errorOf (jump 100)) 126
  checkCode "insufficient initial margin" (errorOf (cross initial fresh fresh (11 * unitQ)).eval) 107
  checkCode "stale flag at purse check" (errorOf (cross initial fresh fresh unitQ false).eval) 106
  checkCode "opening fill outside band" (errorOf (cross initial fresh fresh unitQ true (106 * unitQ)).eval) 130
  unless accept deposited reference correct && !accept deposited reference altered &&
      correct.total == altered.total do
    throw (IO.userError "comparison failure")
  IO.eprintln "PASS  honest split accepted, balanced one-micro-unit shift rejected"
