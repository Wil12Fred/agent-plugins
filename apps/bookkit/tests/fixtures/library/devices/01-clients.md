# <a id="1"></a>1 Device clients

## <a id="1.1"></a>1.1 The client and its versions

```entity
id: reader
type: client-app
name: Door reader client
source: the installer's release notes
checked: 2026-10-01
```

```entity
id: reader-1
type: client-version
name: Door reader client 1
attrs: {of: reader, released: 2023-05-01, status: retired}
source: the installer's release notes
checked: 2026-10-01
```

```entity
id: reader-2
type: client-version
name: Door reader client 2
attrs: {of: reader, released: 2025-06-01, status: current}
source: the installer's release notes
checked: 2026-10-01
```

## <a id="1.2"></a>1.2 Installing the client

```procedure
id: install-reader
title: Install the door reader client
applies_to: [reader, "payments-kb:gw-a"]
steps:
  - {id: s-download, text: "Download the installer of the current version."}
  - {id: s-run, text: "Run it on the computer beside the reader."}
source: the installer's release notes
checked: 2026-10-01
```
