# Privacy

**Public audit** is the only mode. The request, notes and results are public. Uploaded files are not:

1. stored in Netlify Blobs, readable only by this repository's workflow;
2. deleted from there once fetched;
3. encrypted between the two jobs;
4. removed from the results: program output, file profiles, prompts quoting the code, changed lines. File names, checksums, variable names, one output line per located estimate and the estimates stay.

Uploads go to an outside AI service only if the submitter ticks the box. Without it, and if only an outside service is configured, the AI stage is skipped and the page says so.

**Private review is switched off** and cannot be turned on. It must never run through a public repository. It needs:

- accounts and roles with tenant isolation in the database;
- private object storage with encryption at rest and a key per tenant;
- a private queue and one virtual machine per job without network access;
- private report pages behind login, never indexed;
- access logs, retention settings, deletion and export, tested backups;
- an independent security review before any promise of confidentiality.

No claim of regulatory compliance is made.
