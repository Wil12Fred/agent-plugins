# `edid_last_good.py`

A root service that keeps each connected monitor's **last good EDID** as the
kernel's override. Why that is needed is in `SKILL.md`. This file is the tool's
own reference.

## What it does

1. **Holds only a whole EDID.** Header, announced length and every block's
   checksum must be right. A damaged copy would make the 640x480 permanent.
2. **Writes it to** `/sys/kernel/debug/dri/<card>/<connector>/edid_override`.
3. **Asks the monitor again** over I2C after each burst of display events, once
   3 seconds pass with no new one. The override does not hide that answer:
   - the same monitor, or a corrupt answer: the copy stays;
   - a valid answer from a different monitor: the copy is released, the output is
     probed again, and the new EDID is held.

`--dry-run` says what it would hold and needs no root. `--clear` removes every
override.

## Verified state

```yaml
verified_at: 2026-12-14          # measured on the author's machine, not edited
measured_with: the first version of the script, run as a transient unit
measured:
  - claim: without it, waking leaves a corrupt EDID in the log
    result: 6 of the 7 suspends of that night before it started, each about 10 s long
  - claim: with it, waking leaves neither a corrupt EDID nor a 640x480 output
    result: 3 of 3 suspends, each 11 to 16 s long; the editor's panel kept its height
  - claim: a damaged EDID is refused
    result: unit tests (empty, zeros, header, length, checksum)
not_measured:
  - this version as an installed service; it regrouped the event handling afterwards
  - replacing the monitor, or moving the cable to the other GPU (faked in tests only)
  - the NVIDIA driver honouring the debugfs override
  - hibernation, and days of normal use
components: { kernel: "6.18.65-1-lts", driver: "i915", kwin: "6.8.3", python: "3.14" }
```

## Try it, until the next reboot

```bash
cd plugins/workstation/skills/linux-monitor-wake-edid/scripts
python3 edid_last_good.py --dry-run            # names the output and its size
sudo install -m 755 edid_last_good.py /usr/local/sbin/edid-last-good
sudo systemd-run --unit=edid-last-good-trial /usr/local/sbin/edid-last-good
journalctl -u edid-last-good-trial             # "holding 384 bytes"
```

Then suspend three times and look for the two messages of `SKILL.md` §1.

## Install

```bash
sudo systemctl stop edid-last-good-trial       # if it is running
sudo install -m 755 edid_last_good.py /usr/local/sbin/edid-last-good
sudo install -m 644 edid-last-good.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now edid-last-good.service
```

A later change in this repository reaches the machine only by copying it again.

## Undo

```bash
sudo systemctl disable --now edid-last-good.service    # also clears the override
sudo rm /etc/systemd/system/edid-last-good.service /usr/local/sbin/edid-last-good
```

## Limits

- **Not before it starts.** At boot the monitor's first answer is used as it is.
  If that one is corrupt, nothing is held until a good one arrives.
- **A swapped monitor gets the old EDID for some seconds**, until the events go
  quiet and the I2C answer is compared.
- **Without `/dev/i2c-*` a swap goes unnoticed.** The unit loads `i2c_dev` for this.
- **It needs debugfs**, which a kernel in lockdown mode closes.

