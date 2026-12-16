/* Choosing what to attach, in a browser: its own file dialog. */

import { type LocalFile } from "./upload";

export const canPhotograph = false;

function dialog(accept: string): Promise<LocalFile[]> {
  return new Promise((resolve) => {
    const input = document.createElement("input");
    input.type = "file";
    input.multiple = true;
    input.accept = accept;
    input.onchange = () => resolve([...(input.files || [])].map((body) => ({ uri: "", name: body.name, type: body.type, body })));
    input.oncancel = () => resolve([]);
    input.click();
  });
}

export const pickMedia = (_most: number) => dialog("image/*,video/*");
export const pickFiles = () => dialog("");
export const takePhoto = () => Promise.resolve<LocalFile[]>([]);
