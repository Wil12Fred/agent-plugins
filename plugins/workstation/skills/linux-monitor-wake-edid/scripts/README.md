# scripts/

Standalone helpers that back this skill's procedures, kept as real files so they
can be run, read and tested. They travel with the skill on both install paths
(plugin copy and `make install-agents`).

Unlike the other skills' helpers, this one runs as root: **copy** it to a
root-owned path, do not symlink it. See its page.

## Index

| File | Does | Doc |
|---|---|---|
| [`edid_last_good.py`](edid_last_good.py) | Root service: hold each monitor's last good EDID as the kernel's override, so a corrupt answer while waking does not drop the output to 640x480. | [`edid_last_good.md`](edid_last_good.md) |
| [`edid-last-good.service`](edid-last-good.service) | The systemd system unit that runs it; stopping it clears the override. | same |

