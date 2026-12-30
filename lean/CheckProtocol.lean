import Lean
import Soleana.Protocol

open Lean Soleana.Protocol
set_option autoImplicit false

run_cmd do
  for name in [``Valid.start, ``Valid.next, ``Valid.invariants, ``Stake.fixedSupply,
      ``delegation, ``activation, ``leaderWeights, ``voteProjection, ``transferAuthority,
      ``registry, ``supported, ``distinct, ``Valid.identities, ``independentBalances] do
    for axiomName in ← collectAxioms name do
      unless [``propext, ``Classical.choice, ``Quot.sound].contains axiomName do
        throwError "{name} depends on unexpected axiom {axiomName}"

structure Cursor where
  bytes : ByteArray
  pos : Nat := 0

abbrev Parse := StateT Cursor Option

private def word (width : Nat) : Parse Nat := do
  let c ← get
  let stop := c.pos + width
  guard (stop ≤ c.bytes.size)
  let mut n := 0
  for i in [c.pos:stop] do n := n * 256 + c.bytes[i]!.toNat
  set {c with pos := stop}
  return n

private def lit (width : Nat) : Parse Expr := do
  return mkRawNatLit (← word width)

private def header : Parse Expr := do
  return mkAppN (mkConst ``Header.mk) #[← lit 1, ← lit 1, ← lit 1, ← lit 8,
    ← lit 8, ← lit 32, ← lit 32, ← lit 32]

private def ledger : Parse Expr := do
  let coins := mkAppN (mkConst ``Soleana.State.mk) #[← lit 8, ← lit 8, ← lit 8, ← lit 8]
  let second ← lit 32
  let live := mkApp2 (mkConst ``Choices.mk) (← lit 1) (← lit 1)
  let pending := mkApp2 (mkConst ``Choices.mk) (← lit 1) (← lit 1)
  return mkApp2 (mkConst ``Ledger.mk) coins (mkApp3 (mkConst ``Stake.mk) second live pending)

private def stateOpening : Parse Expr := do
  let accounts ← ledger
  let schedule := mkAppN (mkConst ``Schedule.mk) #[← lit 32, ← lit 1, ← lit 32, ← lit 1]
  return mkApp2 (mkConst ``Opening.mk) accounts schedule

private def rows : Parse Expr := do
  let count ← word 1
  guard (count ≤ 8)
  let mut values := #[]
  for _ in [:count] do
    let m := mkAppN (mkConst ``Message.mk) #[← lit 1, ← lit 32, ← lit 8, ← lit 1, ← lit 1, ← lit 8]
    values := values.push (mkAppN (mkConst ``Row.mk) #[m, ← lit 1, ← lit 1, ← lit 64])
  let ty := mkConst ``Row
  return values.foldr (fun r tail => mkApp3 (mkConst ``List.cons [.zero]) ty r tail)
    (mkApp (mkConst ``List.nil [.zero]) ty)

private def claim : Parse Expr := do
  guard ((← word 4) == 0x534c4e32)
  let h ← header
  let pre ← stateOpening
  let post ← stateOpening
  return mkApp4 (mkConst ``Valid) h pre (← rows) post

private def refl (ty value : Expr) : Parse Expr := do
  guard ((← word 1) == 0x52)
  return mkApp2 (mkConst ``Eq.refl [.one]) ty value

-- The proof reader has no access to the expected type. Only these constructors can cross the wire.
private def evidence : Parse Expr := do
  let tag ← word 1
  let h ← header
  if tag == 0x47 then
    return mkApp2 (mkConst ``Valid.start) h (← refl (mkConst ``Bool) (mkConst ``Bool.true))
  guard (tag == 0x4e)
  let pre ← ledger
  let post ← ledger
  let rs ← rows
  let allowedProof ← refl (mkConst ``Bool) (mkConst ``Bool.true)
  let ty := mkConst ``Ledger
  let trace ← refl (mkApp (mkConst ``Option [.zero]) ty) (mkApp2 (mkConst ``Option.some [.zero]) ty post)
  return mkAppN (mkConst ``Valid.next) #[h, pre, rs, post, allowedProof, trace]

private def declaration : Parse Declaration := do
  let type ← claim
  let value ← evidence
  let c ← get
  guard (c.pos == c.bytes.size)
  return .thmDecl {name := `Soleana.checkedProtocol, levelParams := [], type, value}

-- Render the actual kernel type for comparison with the independent reader.
private partial def render (e : Expr) : String :=
  match e with
  | .lit (.natVal n) => toString n
  | .const name _ => name.toString
  | _ =>
    let args := e.getAppArgs.toList.map render
    "(" ++ String.intercalate " " (render e.getAppFn :: args) ++ ")"

private def check (env : Environment) (packet : ByteArray) : IO String := do
  let some (d, _) := declaration.run ⟨packet, 0⟩ | return "reject"
  let .thmDecl thm := d | return "reject"
  let start ← IO.monoNanosNow
  match env.addDeclCore 2000000 2048 d none true with
  | .ok _ =>
    let elapsed := (← IO.monoNanosNow) - start
    return s!"accept {elapsed} {render thm.type}"
  | .error .interrupted | .error .excessiveMemory => return "unavailable"
  | .error _ => return "reject"

private def readExact (stream : IO.FS.Stream) (size : Nat) : IO ByteArray := do
  let mut data := ByteArray.empty
  while data.size < size do
    let part ← stream.read (size - data.size).toUSize
    if part.isEmpty then break
    data := data ++ part
  return data

def main : IO Unit := do
  initSearchPath (← findSysroot)
  let env ← importModules #[{module := `Soleana.Protocol}] {} 0
  let input ← IO.getStdin
  let output ← IO.getStdout
  output.putStrLn "ready"
  output.flush
  repeat
    let size ← readExact input 2
    if size.isEmpty then break
    if size.size != 2 then throw (IO.userError "truncated frame")
    let n := size[0]!.toNat * 256 + size[1]!.toNat
    if n == 0 || n > 2515 then
      output.putStrLn "reject"
      output.flush
      break
    let packet ← readExact input n
    if packet.size != n then throw (IO.userError "truncated packet")
    let task ← IO.asTask (check env packet)
    output.putStrLn (← IO.ofExcept task.get)
    output.flush
