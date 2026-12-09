# Exact parser error positions

The generated `eigen_cas.h` exports `uint32_t eigen_error_offset(void)`.
After `eigen_eval`, this is the byte offset of the parser's offending token in
the **same input string passed to that call**, or `UINT32_MAX` when no exact
source position was established. End-of-input errors may point to the input's
terminating position. For an unterminated string the token begins at its
opening quote. Multiple statements retain offsets relative to the complete
original input, not the current line or internal scanner substring.

Only the scanner's syntax-error function publishes a position. Domain errors,
output overflow, allocation failures, work-limit failures and cancellation
remain unknown. Startup scripts and integration-rule buffers cannot be
mistaken for user input: the captured pointer must lie within the exact
current input extent. Numeric pointer-range checks avoid subtracting unrelated
C pointers. A new evaluation, export, display or configuration clears the
previous position; cleanup after a failed evaluation preserves the captured
integer for the caller to read.

The scanner reports its original error message directly. It no longer echoes
the input into the result buffer first, which could turn a syntax error near
the 4096-byte input limit into an unrelated output-buffer overflow.

`eigen_import_session` uses the same parser. Any offset from that operation
refers to the saved replay string, so a product must not apply it to the user's
expression editor. Likewise, a natural-math document's neutral representation
can differ from its serialized Eigenmath input. A UI must either use a verified
mapping or show the actual submitted CAS source before highlighting the byte.

The sanitized display contract also checks parser offsets for missing operands,
bad delimiters, multiple statements, end of input and unterminated strings;
a one-byte output buffer must still preserve the real syntax error. It checks
that subsequent successful calls and domain/OOM/output failures do not inherit
a stale position.
