import Soleana.Gate
import Percolator.Core.Impl.TradeFill
import Soleana.Oracle

/- Soleana • two traders, one synthetic market. Upstream Lean business
   functions run directly. Account construction, custody, signatures and
   consensus are outside this fixture. See README.md for the exact scope. -/
namespace Soleana
open Percolator Percolator.Core.Impl Percolator.Core.Impl.TradeFill
open LeanSVM.Verify.Query (Scalar)

def unitQ : UInt64 := 1_000_000
def seed : UInt64 := 100 * unitQ
def deposited : Nat := 2 * seed.toNat
def startSlot : UInt64 := 100
def maxMove : UInt64 := 75

def terms (price last : UInt64) : TradeStep.Terms :=
  { mark := price, imBps := 1000, mmBps := 500, minMargin := 1, lendBps := 5000
    active := true, feeBps := 0, maxContracts := 1_000_000 * unitQ
    premTop := 0, premSpeed := 0, lastSlot := last, premium := false }

structure Trader where
  free : UInt64
  leg : Position

structure Market where
  book : Book
  mark : UInt64
  slot : UInt64
  remL : UInt64 := 0
  remS : UInt64 := 0

def fresh : Trader := ⟨seed, ⟨0, 0, 0, 0, 0, 0, 0⟩⟩
def initial : Market :=
  { book := ⟨⟨K_ZERO, 0, 0⟩, ⟨K_ZERO, 0, 0⟩, ⟨0, 0, 0, 0⟩, 0, 0, PREM_ZERO, 0, PREM_ZERO⟩
    mark := 100 * unitQ, slot := startSlot }

/-- Single-position specialization of the purse bookkeeping after a fill. -/
def finish (t : TradeStep.Terms) (m : Book) (young : Bool) (who : Trader)
    (leg : Position) (flow : Tally) : Scalar Trader := do
  let p : Purse := ⟨who.free, who.leg.lock, who.leg.mm, who.leg.im, ⟨0, 0, 0, 0, false⟩⟩
  let p ← p.add who.leg leg flow
  let p ← p.settled
  let (p, leg) := topUp p leg
  let credit ← Settle.credit t.toTerms m.pool leg.unpaid
  p.check young credit
  return ⟨p.free, leg⟩

/-- Both sides agree to the mark, except in the explicit limit test.
    A stale flag is injected at the purse boundary for one negative test. -/
def cross (m : Market) (a b : Trader) (qty : UInt64)
    (young : Bool := true) (price : UInt64 := 0) : Scalar (Market × Trader × Trader) := do
  let t := terms m.mark m.slot
  let (book, (x, f), (y, g)) ← fill t ⟨qty, price⟩ m.slot m.book a.leg b.leg
  let a ← finish t book young a x f
  let b ← finish t book young b y g
  return ({ m with book }, a, b)

/-- Update the mark through the actual Op 4 calculation. The caller supplies
    the price and slot. Authority and account reads belong to the future cluster. -/
def update (m : Market) (price slot : UInt64) : Except UInt64 Market := do
  let b := m.book
  let input : Oracle.Seen :=
    ⟨price, m.slot, m.mark, maxMove, 0, b.long.contracts, b.short.contracts, b.long.units,
     b.short.units, b.long.k, b.short.k, m.remL, m.remS, b.premium, b.premiumSlot, b.fundingOwed⟩
  let z ← (Oracle.move input slot).eval
  let book := { b with long := { b.long with k := z.kLong },
                         short := { b.short with k := z.kShort }, fundingOwed := z.owed }
  return ⟨book, price, slot, z.remLong, z.remShort⟩

def nextMark (m : Market) (target : UInt64) : UInt64 :=
  let step := m.mark * maxMove / 10_000
  min (m.mark + step) (max (m.mark - step) target)

/- The following errors are local fixture assertions, outside Core's error space.
   9001 = target not reached, 9002 = unexpected open, 9003 = non-flat close. -/
def walk (target : UInt64) : Nat → Market → Except UInt64 Market
  | 0, m => if m.mark == target then .ok m else .error 9001
  | fuel + 1, m => do
    if m.mark == target then return m
    let m ← update m (nextMark m target) (m.slot + 2)
    walk target fuel m

structure Run where
  receipt : Receipt
  updates : Nat
  initialMargin : Nat
  locked : Nat

def clearLeg (x : Position) : Bool :=
  x.long == 0 && x.short == 0 && x.lock == 0 && x.unpaid == 0 && x.mm == 0 && x.im == 0

/-- Fixed scenarios only. Amounts and prices are in millionths. No keeper in
    between price changes. The reverse fill settles both legs at the new mark. -/
def roundTrip (qty target : UInt64) : Except UInt64 Run := do
  let (opened, ann, bob) ← (cross initial fresh fresh qty).eval
  if !(ann.leg.long == qty && bob.leg.short == qty && opened.book.openLegs == 2 &&
       opened.book.long.contracts == qty && opened.book.short.contracts == qty) then
    throw 9002
  let moved ← walk target 32 opened
  let (closed, b, a) ← (cross moved bob ann qty).eval
  let m := closed.book
  if !(clearLeg a.leg && clearLeg b.leg && m.openLegs == 0 &&
       m.long.contracts == 0 && m.short.contracts == 0 && m.long.units == 0 && m.short.units == 0 &&
       m.fees == 0 && m.pool.cash == 0 && m.pool.owed == 0 && m.pool.insurance == 0 && m.pool.lent == 0)
    then throw 9003
  return ⟨⟨a.free.toNat, b.free.toNat⟩, (moved.slot.toNat - startSlot.toNat) / 2,
    ann.leg.im.toNat, ann.leg.lock.toNat⟩

def replay (qty target : UInt64) : Except UInt64 Receipt :=
  (roundTrip qty target).map Run.receipt

def jump (slot : UInt64) : Except UInt64 Market := do
  let (m, _, _) ← (cross initial fresh fresh (5 * unitQ)).eval
  update m (110 * unitQ) slot

def errorOf {α : Type} : Except UInt64 α → UInt64
  | .error code => code
  | .ok _ => 0

def reference : Except UInt64 Receipt := replay (5 * unitQ) (110 * unitQ)
def correct : Receipt := ⟨150_000_000, 50_000_000⟩
def altered : Receipt := ⟨150_000_001, 49_999_999⟩

end Soleana
