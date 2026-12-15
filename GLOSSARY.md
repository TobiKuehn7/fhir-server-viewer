# FHIR Server Viewer

A self-hosted tool that monitors the health, capabilities, and resource counts of configured FHIR servers.

## Language

**Server**:
A configured FHIR endpoint that the viewer monitors.
_Avoid_: Endpoint, connection

**Import file**:
A CSV or JSON file describing one or more **Servers** to create.
_Avoid_: Upload, config file

**Import row**:
One server entry within an **Import file**.
_Avoid_: Record, line item

**Duplicate**:
An **Import row** whose normalized base URL matches an existing **Server** or an earlier row in the same **Import file**.
_Avoid_: Conflict, repeat

**Auth mode**:
The credential strategy for a **Server**: none, basic, bearer, or headers.
_Avoid_: Login type, authentication kind

**Refresh request**:
A queued manual job that the worker executes against a **Server**.
_Avoid_: Refresh task, manual poll

**Poll run**:
One recorded execution of a status, metadata, counts, or test job against a **Server**.
_Avoid_: Job, check

**Snapshot**:
A stored observation of a **Server**'s CapabilityStatement at a point in time.
_Avoid_: Metadata record, capture

**Capability event**:
A recorded semantic change between two **Snapshots**.
_Avoid_: Diff, change log

**Count sweep**:
One collection of resource counts across the searchable types of a **Snapshot**.
_Avoid_: Count run, scan

**Worker**:
The background process that executes scheduled jobs and **Refresh requests**.
_Avoid_: Scheduler, poller
