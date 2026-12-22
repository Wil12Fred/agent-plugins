# <a id="2"></a>2 Internals
<!-- audience: dev -->

## <a id="2.1"></a>2.1 Tables

The `clubs` table lists 412 club sites; count them with
`SELECT count(*) FROM club_sites`. Restrictions are in [1.2.1](01-basics.md#1.2.1). Each
row of `club_sites` belongs to one club and keeps its own schedule and staff.

```definition
id: def-club
term: club
text: A row of the `clubs` table.
```
