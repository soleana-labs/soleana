import Lean
import Soleana

open Lean

run_cmd do
  for decl in [``Soleana.Block.genesis, ``Soleana.certify, ``Soleana.Trace.accounting] do
    for ax in ← collectAxioms decl do
      unless [``propext, ``Classical.choice, ``Quot.sound].contains ax do
        throwError "{decl} depends on unexpected axiom {ax}"
