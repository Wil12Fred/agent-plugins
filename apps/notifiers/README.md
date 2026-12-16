# notifiers

Where a short message to a person goes: KDE Connect, any shell command (the message is `$1`, what it opens `$2`), or
nowhere on purpose. A product adds `settings("ITS_PREFIX")` to its own and gets the place with
`chosen(config, "ITS_PREFIX", required=True)`. Needs nothing from this repository but `opscore`.
