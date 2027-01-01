import Soleana.Vault
open Soleana.Vault

def vault : Program := ⟨1, 2, 3, [10, 20]⟩

theorem approved : Certified vault (compile vault) := certify vault (compile vault) rfl rfl
