import Lean
import Soleana.Offline

open Lean Soleana.Offline
set_option autoImplicit false

run_cmd do
  for name in [``Valid.genesis, ``Valid.next, ``transfer, ``compose, ``settlement,
      ``Valid.accounting, ``Soleana.Counter.overflow] do
    for dep in ← collectAxioms name do
      unless [``propext, ``Classical.choice, ``Quot.sound].contains dep do
        throwError "{name} depends on unexpected axiom {dep}"

structure Cursor where
  bytes : ByteArray
  pos : Nat := 0

abbrev Parse := StateT Cursor Option

private def word (width : Nat) : Parse Nat := do
  let c ← getThe Cursor
  let stop := c.pos + width
  guard (stop ≤ c.bytes.size)
  let mut n := 0
  for i in [c.pos:stop] do n := n * 256 + c.bytes[i]!.toNat
  set {c with pos := stop}
  return n

private def record (ctor : Name) (widths : List Nat) : Parse Expr := do
  let mut e := mkConst ctor
  for width in widths do e := mkApp e (mkRawNatLit (← word width))
  return e

private def list (type : Name) (xs : Array Expr) : Expr :=
  let t := mkConst type
  xs.foldr (fun x tail => mkApp3 (mkConst ``List.cons [.zero]) t x tail)
    (mkApp (mkConst ``List.nil [.zero]) t)

private def header : Parse Expr := do
  guard ((← word 4) == 0x534c4e33)
  record ``Header.mk [8, 8, 32, 32, 32]

private def view : Parse Expr := do
  let n ← word 1
  guard (n ≤ 7)
  let mut entries := #[]
  for _ in [:n] do entries := entries.push (← record ``Account.mk [2, 1, 32, 8])
  return list ``Account entries

structure Args where
  h : Expr
  pre : Expr
  rows : Array Expr
  post : Expr

private def arguments : Parse Args := do
  let h ← header
  let pre ← view
  let n ← word 1
  guard (n ≤ 2)
  let mut rows := #[]
  for _ in [:n] do rows := rows.push (← record ``Row.mk [1, 2, 2, 8, 32, 32, 8, 64, 1, 1])
  return ⟨h, pre, rows, ← view⟩

private def refl (ty val : Expr) := mkApp2 (mkConst ``Eq.refl [.one]) ty val
private def truth := refl (mkConst ``Bool) (mkConst ``Bool.true)
private def result (s : Expr) : Expr :=
  let ty := mkConst ``View
  refl (mkApp (mkConst ``Option [.zero]) ty) (mkApp2 (mkConst ``Option.some [.zero]) ty s)

private def steps (a : Args) : Parse Expr := do
  let mut frames := #[]
  let mut prev := a.pre
  for row in a.rows, i in [:a.rows.size] do
    let op ← word 1
    let next ← if i + 1 < a.rows.size then view else pure a.post
    let args := row.getAppArgs
    let proof ← if op == 0x50 then do
      let nat := mkConst ``Nat
      pure (mkAppN (mkConst ``transfer) #[prev, row, next, refl nat (mkRawNatLit 0),
        truth, refl nat args[8]!, refl (mkConst ``View) next])
    else do
      guard (op == 0x52 && args[0]! != mkRawNatLit 0)
      pure (result next)
    frames := frames.push (prev, row, next, proof)
    prev := next
  guard ((← word 1) == 0x52)
  let mut tail := list ``Row #[]
  let mut trace := result a.post
  for (s, r, n, proof) in frames.reverse do
    trace := mkAppN (mkConst ``compose) #[s, r, n, tail, a.post, proof, trace]
    tail := mkApp3 (mkConst ``List.cons [.zero]) (mkConst ``Row) r tail
  return trace

-- Decode a closed term independently of the expected proposition.
private def evidence : Parse Expr := do
  let op ← word 1
  if op == 0x47 then
    let h ← header
    guard ((← word 1) == 0x52)
    return mkApp2 (mkConst ``Valid.genesis) h truth
  guard (op == 0x54 || op == 0x44)
  let a ← arguments
  guard ((← word 1) == 0x52)
  let trace ← if op == 0x54 then steps a else do
    guard ((← word 1) == 0x52)
    pure (result a.post)
  return mkAppN (mkConst ``Valid.next) #[a.h, a.pre, list ``Row a.rows, a.post, truth, trace]

private def decode : Parse (Expr × Expr) := do
  let a ← arguments
  let type := mkApp4 (mkConst ``Valid) a.h a.pre (list ``Row a.rows) a.post
  let proof ← evidence
  let c ← getThe Cursor
  guard (c.pos == c.bytes.size)
  return (type, proof)

private def nodes : Expr → Nat
  | .app f x => 1 + nodes f + nodes x
  | _ => 1

private partial def render (e : Expr) : String :=
  match e with
  | .lit (.natVal n) => toString n
  | .const name _ => name.toString
  | _ => "(" ++ String.intercalate " " (render e.getAppFn :: e.getAppArgs.toList.map render) ++ ")"

private def check (data : ByteArray) : IO String := do
  let start ← IO.monoNanosNow
  let some ((type, value), _) := decode.run ⟨data, 0⟩ | return "reject"
  let count := nodes value
  if count > 4096 then return "reject"
  let d := Declaration.thmDecl {name := `Soleana.checkedOffline, levelParams := [], type, value}
  let decoded ← IO.monoNanosNow
  initSearchPath "/tool"
  let env ← importModules #[{module := `Soleana.Offline}] {} 0
  let loaded ← IO.monoNanosNow
  match env.addDeclCore 2000000 2048 d none true with
  | .ok _ =>
    let elapsed := (← IO.monoNanosNow) - loaded
    return s!"accept {decoded-start} {loaded-decoded} {elapsed} {count} {render type}"
  | .error .interrupted | .error .excessiveMemory => return "unavailable"
  | .error _ => return "reject"

def main : IO Unit := do
  let input ← IO.getStdin
  let mut data := ByteArray.empty
  repeat
    let part ← input.read (2401 - data.size).toUSize
    if part.isEmpty then break
    data := data ++ part
    if data.size > 2400 then
      IO.println "reject"
      return
  IO.println (← check data)
