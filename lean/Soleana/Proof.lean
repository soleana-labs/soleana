import Lean

namespace Soleana.Proof
open Lean
set_option autoImplicit false

structure Cursor where
  bytes : ByteArray
  pos : Nat := 0

abbrev Parse := StateT Cursor Option

def word (width : Nat) : Parse Nat := do
  let c ← getThe Cursor
  let stop := c.pos + width
  guard (stop ≤ c.bytes.size)
  let mut n := 0
  for i in [c.pos:stop] do n := n * 256 + c.bytes[i]!.toNat
  set {c with pos := stop}
  return n

def record (ctor : Name) (widths : List Nat) : Parse Expr := do
  let mut e := mkConst ctor
  for width in widths do e := mkApp e (mkRawNatLit (← word width))
  return e

def list (type : Name) (xs : Array Expr) : Expr :=
  let t := mkConst type
  xs.foldr (fun x tail => mkApp3 (mkConst ``List.cons [.zero]) t x tail)
    (mkApp (mkConst ``List.nil [.zero]) t)

def refl (ty val : Expr) := mkApp2 (mkConst ``Eq.refl [.one]) ty val
def truth := refl (mkConst ``Bool) (mkConst ``Bool.true)
private def nodes : Expr → Nat
  | .app f x => 1 + nodes f + nodes x
  | _ => 1

private partial def render (e : Expr) : String :=
  match e with
  | .lit (.natVal n) => toString n
  | .const name _ => name.toString
  | _ => "(" ++ String.intercalate " " (render e.getAppFn :: e.getAppArgs.toList.map render) ++ ")"

def environment (moduleName : Name) : IO Environment := do
  initSearchPath "/tool"
  importModules #[{module := moduleName}] {} 0

def check (load : IO Environment) (decode : Parse (Expr × Expr)) (data : ByteArray) : IO String := do
  let start ← IO.monoNanosNow
  let some ((type, value), _) := decode.run ⟨data, 0⟩ | return "reject"
  let count := nodes value
  if count > 4096 then return "reject"
  let d := Declaration.thmDecl {name := `Soleana.checkedBlock, levelParams := [], type, value}
  let decoded ← IO.monoNanosNow
  let env ← load
  let loaded ← IO.monoNanosNow
  match env.addDeclCore 2000000 2048 d none true with
  | .ok _ =>
    let elapsed := (← IO.monoNanosNow) - loaded
    return s!"accept {decoded-start} {loaded-decoded} {elapsed} {count} {render type}"
  | .error .interrupted | .error .excessiveMemory => return "unavailable"
  | .error _ => return "reject"

def run (moduleName : Name) (decode : Parse (Expr × Expr)) (limit : Nat) : IO Unit := do
  let input ← IO.getStdin
  let mut data := ByteArray.empty
  repeat
    let part ← input.read (limit + 1 - data.size).toUSize
    if part.isEmpty then break
    data := data ++ part
    if data.size > limit then
      IO.println "reject"
      return
  IO.println (← check (environment moduleName) decode data)

end Soleana.Proof
