import Lean
import Soleana

open Lean

set_option autoImplicit false

structure Statement where
  binding : Nat
  parent : Nat
  slot : Nat
  pre : List Nat
  txs : List (List Nat)
  post : List Nat
  codes : List Nat
  deriving FromJson

structure Evidence where
  rule : Nat
  binding : Nat
  steps : List (List Nat)
  deriving FromJson

structure Request where
  claim : Statement
  proof : Evidence
  deriving FromJson

private def listExpr (ty : Expr) (xs : List Expr) : Expr :=
  xs.foldr (fun x acc => mkApp3 (mkConst ``List.cons [Level.zero]) ty x acc)
    (mkApp (mkConst ``List.nil [Level.zero]) ty)

private def state : List Nat → Option Expr
  | [a,b,c,d] => some (mkAppN (mkConst ``Soleana.State.mk) (#[a,b,c,d].map mkNatLit))
  | _ => none

private def tx : List Nat → Option Expr
  | [a,b,c] => some (mkAppN (mkConst ``Soleana.Tx.mk) (#[a,b,c].map mkNatLit))
  | _ => none

private def statement (c : Statement) : Option Expr := do
  return mkAppN (mkConst ``Soleana.Block) #[
    mkNatLit c.binding, mkNatLit c.parent, mkNatLit c.slot, ← state c.pre,
    listExpr (mkConst ``Soleana.Tx) (← c.txs.mapM tx), ← state c.post,
    listExpr (mkConst ``Nat) (c.codes.map mkNatLit)]

private def refl (ty val : Expr) : Expr :=
  mkApp2 (mkConst ``Eq.refl [Level.one]) ty val

-- Each instruction expands to one application of Trace.step. The kernel checks the
-- refl argument by reducing execute, including the fee and failure branches.
private def decode (c : Statement) (p : Evidence) : Option Expr := do
  if p.rule == 0 then
    guard p.steps.isEmpty
    return mkApp (mkConst ``Soleana.Block.genesis) (mkNatLit p.binding)
  guard (p.rule == 1 && p.steps.length == c.txs.length)
  let start ← state c.pre
  let mut prev := start
  let mut frames := #[]
  for t in c.txs, row in p.steps do
    let code :: balances := row | none
    let next ← state balances
    frames := frames.push (prev, ← tx t, next, mkNatLit code)
    prev := next
  let endState := prev
  let st := mkConst ``Soleana.State
  let nat := mkConst ``Nat
  let pairTy := mkApp2 (mkConst ``Prod [Level.zero, Level.zero]) st nat
  let optTy := mkApp (mkConst ``Option [Level.zero]) pairTy
  let mut trace := mkApp (mkConst ``Soleana.Trace.stop) endState
  let mut ts := listExpr (mkConst ``Soleana.Tx) []
  let mut rs := listExpr nat []
  for (s, t, n, r) in frames.reverse do
    let pair := mkApp4 (mkConst ``Prod.mk [Level.zero, Level.zero]) st nat n r
    let ok := refl optTy (mkApp2 (mkConst ``Option.some [Level.zero]) pairTy pair)
    trace := mkAppN (mkConst ``Soleana.Trace.step) #[s, t, n, r, ts, endState, rs, ok, trace]
    ts := mkApp3 (mkConst ``List.cons [Level.zero]) (mkConst ``Soleana.Tx) t ts
    rs := mkApp3 (mkConst ``List.cons [Level.zero]) nat r rs
  return mkAppN (mkConst ``Soleana.certify) #[mkNatLit p.binding, mkNatLit c.parent,
    start, ts, endState, rs, trace, refl (mkConst ``Bool) (mkConst ``Bool.true)]

private def check (env : Environment) (request : Request) : Bool := Id.run do
  let c := request.claim
  if c.txs.length > 8 || c.codes.length > 8 || request.proof.steps.length > 8 then
    return false
  let some type := statement c | return false
  let some value := decode c request.proof | return false
  let decl := Declaration.thmDecl {
    name := `Soleana.checkedBlock, levelParams := [], type, value }
  -- Discard the extended environment so the next proof cannot depend on this one.
  return (env.addDeclCore 2000000 2048 decl none true).isOk

def main : IO Unit := do
  initSearchPath (← findSysroot)
  let env ← importModules #[{module := `Soleana}] {} 0
  let input ← IO.getStdin
  let output ← IO.getStdout
  output.putStrLn "ready"
  output.flush
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let start ← IO.monoNanosNow
    let mut accepted := false
    if line.utf8ByteSize ≤ 4096 then
      if let .ok req := Json.parse line >>= fromJson? (α := Request) then
        accepted := check env req
    let elapsed := (← IO.monoNanosNow) - start
    output.putStrLn s!"{if accepted then "accept" else "reject"} {elapsed}"
    output.flush
