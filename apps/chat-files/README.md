# chat-files

What is attached to a chat's message, for a server that has one: kept for a while, prepared, and put
in words for a model. Standard library only; `ffmpeg` and `ffprobe` when they are there, for videos.

- `Files(folder, transcriber).keep(source, size, name, type)` stores a file in a folder of its own and
  prepares it: still frames of a video, and the words of a recording when `transcriber` (a command
  given the path) is set. `of(ids)` finds them, `drop(id)` deletes one, and each lives 30 days.
- `hear(source, size, type)` is a spoken turn's words, `""` for silence, and keeps nothing: the
  recording is written for the transcriber and deleted once it answers. `Refused` for what is no
  recording (`SOUNDS`), `Unheard` when no transcriber is set or it failed.
- `for_chat(text, files)` is the message for a model that opens no file: texts are put in it, pictures
  are named with the `@` that makes the model's own program send them. `for_session` names paths, for a
  session that opens files itself. `needs_sight(files)`: the model must be one that sees.
- `Kept.shown()` is what an app may know of a file: where it lies stays on the machine.

A name is never trusted as a path, and an id is sixteen random hex digits. Who may send a file, and
whose it is, is the server's to decide: give each owner a folder of its own.
