# Persisted previous result

The UI emits `last` for Ans. The compact evaluator stores the previous
successful nonempty result as its actual expression tree in the reserved LAST
slot. Reading `last` returns that value without reevaluating it in subsequently
changed bindings. For example, `x`, then `x=9`, then `last` still returns the
previous symbolic result `x`. An assignment without a printed result preserves
Ans. Before the first result, reading Ans reports `Ans is not available`.

Session export now includes `last=quote(value)`, including full roundtrip
binary64 precision. `eigen_import_session` is the sole replay entry that accepts
this record; it installs the quoted tree without evaluating its contents.
Ordinary `eigen_eval` rejects assigning `last`, defining `last(...)`, indexed
assignment to `last`, or using it as a writable loop variable. Other variable
and function session syntax is unchanged. Historical saves without a result
record still load; their first new successful result creates Ans.

The engine phase imports the saved session before evaluation and commits the
new session only after complete successful export. Expression errors,
cancellation, exhausted memory, output overflow and unrepresentable result
values preserve both earlier variables and Ans. There is no second persistent
copy of a 4096-byte expression or result and no phase-ABI field change.

`check_ans.py BUILD` starts a new sanitized host process for every real engine
phase and passes only the serialized session between them. It checks exact
fractions, symbolic results after rebinding, tensor indexing, strings,
arbitrary-precision integers, float roundtrips, an earlier saved session,
reserved-name errors, and every failure boundary above under 32/48 KiB quotas.
`check_capacity.py BUILD --out OUTPUT` additionally exercises saved Ans through
fresh actual production ARM engine modules and the synthetic OS provider.
