import Soleana.Proof
import Soleana.Admission

open Lean Soleana.Vault Soleana.Admission Soleana.Proof
set_option autoImplicit false

run_cmd do
  for name in [``certify, ``immutable, ``Admission.vault, ``Step.checked, ``Block.single,
      ``Block.pair] do
    for dep in ← collectAxioms name do
      unless [``propext, ``Classical.choice, ``Quot.sound].contains dep do
        throwError "{name} depends on unexpected axiom {dep}"

private def octets (n : Nat) : Parse (Array Expr) := do
  guard (n ≤ 12)
  let mut xs := #[]
  for _ in [:n] do xs := xs.push (mkRawNatLit (← word 1))
  return xs

private def state : Parse Expr := do
  let funds ← record ``Funds.mk [8, 8, 8, 8]
  return mkApp4 (mkConst ``View.mk) funds (mkRawNatLit (← word 8))
    (mkRawNatLit (← word 1)) (mkRawNatLit (← word 1))

private def row : Parse Expr := do
  let q ← record ``Request.mk [1, 32, 32, 32, 32, 8]
  let publisher := mkRawNatLit (← word 32)
  let code := list ``Nat (← octets (← word 1))
  let target := list ``Nat (← octets (← word 1))
  return mkAppN (mkConst ``Row.mk) #[q, publisher, code, target, ← state, ← state,
    mkRawNatLit (← word 1), mkRawNatLit (← word 1)]

private def certificate : Parse Expr := do
  let n ← word 1
  if n == 0 then return mkConst ``Admission.absent
  guard (37 ≤ n && n ≤ 44 && (← word 1) == 0x56)
  let id := mkRawNatLit (← word 32)
  let bytes ← octets (n - 33)
  let p := mkApp4 (mkConst ``Program.mk) bytes[0]! bytes[1]! bytes[2]!
    (list ``Nat (bytes.extract 3 bytes.size))
  let code := list ``Nat bytes
  let link := refl (mkApp (mkConst ``List [.zero]) (mkConst ``Nat)) code
  let safety := mkApp4 (mkConst ``certify) p code truth link
  return mkApp4 (mkConst ``Admission.vault) id p code safety

private def step (r : Expr) : Parse Expr := do
  let a ← certificate
  let b ← certificate
  guard ((← word 1) == 0x52)
  return mkApp4 (mkConst ``Step.checked) r a b truth

private def decode : Parse (Expr × Expr) := do
  let binding := mkRawNatLit (← word 32)
  let count ← word 1
  guard (count == 1 || count == 2)
  let mut rows := #[]
  for _ in [:count] do rows := rows.push (← row)
  let claim := mkApp2 (mkConst ``Block) binding (list ``Row rows)
  guard ((← word 1) == 0x42)
  let digest := mkRawNatLit (← word 32)
  let first ← step rows[0]!
  let term ← if count == 1 then
    pure (mkApp3 (mkConst ``Block.single) digest rows[0]! first)
  else do
    let second ← step rows[1]!
    let deploy := refl (mkConst ``Nat) (mkRawNatLit 1)
    pure (mkAppN (mkConst ``Block.pair) #[digest, rows[0]!, rows[1]!, first, second, deploy, deploy])
  let c ← getThe Cursor
  guard (c.pos == c.bytes.size)
  return (claim, term)

private def readExact (input : IO.FS.Stream) (n : Nat) : IO ByteArray := do
  let mut data := ByteArray.empty
  while data.size < n do
    let part ← input.read (n - data.size).toUSize
    if part.isEmpty then break
    data := data ++ part
  return data

def main (args : List String) : IO Unit := do
  if args != ["--batch"] then
    return ← Soleana.Proof.run `Soleana.Admission decode 768
  let env ← environment `Soleana.Admission
  let input ← IO.getStdin
  let output ← IO.getStdout
  repeat
    let head ← readExact input 2
    if head.isEmpty then return
    if head.size != 2 then throw <| IO.userError "short length"
    let len := head[0]!.toNat * 256 + head[1]!.toNat
    if len > 768 then throw <| IO.userError "input size"
    let data ← readExact input len
    if data.size != len then throw <| IO.userError "short frame"
    let job ← IO.asTask (Soleana.Proof.check (pure env) decode data)
    let result ← IO.ofExcept job.get
    output.putStrLn result
    output.flush
