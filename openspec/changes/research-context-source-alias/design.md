## Context
Real R02/R08 reached the exploration soft threshold while old discovery metadata remained uncompressed. Complete input is still checked on every request.

## Decisions
At the complete request boundary, attempt bounded compaction at most four times per Run when uncompressed older discovery results exist and the Research soft threshold would otherwise stop exploration, or when synthesis would exceed the hard envelope. Keep all read bodies, current tool results and matching tool calls. Preserve source identity and useful title in a compact discovery index; never register or elevate evidence from it. Remeasure the complete request; if the target cannot be achieved, keep existing stop behavior. Hard limits remain unchanged.

Run-local aliases map only identities registered in the active ledger; mapping survives compaction and never grants authorization. Reject unknown, foreign or revoked sources using the existing request and commit revalidation. Preserve model selection of supporting sources; never infer citations from aliases or search metadata. Source mapping is ephemeral and serialized durable records retain original IDs.

## Risks
Compaction may remove useful discovery details. Retain current results and provide reread/search capability. Alias integration must cover every Research input and final answer without altering other modes. Validate with real provider and isolate test fixtures.
