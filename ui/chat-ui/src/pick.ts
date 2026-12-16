/* Choosing what to attach, with the phone's own pickers: they show the person's files, and this
 * app is given only the ones chosen. Cancelled: nothing. */

import * as DocumentPicker from "expo-document-picker";
import * as ImagePicker from "expo-image-picker";

import { type LocalFile } from "./upload";

export const canPhotograph = true;

function named(assets: ImagePicker.ImagePickerAsset[]): LocalFile[] {
  return assets.map((asset, i) => {
    const type = asset.mimeType || (asset.type === "video" ? "video/mp4" : "image/jpeg");
    return { uri: asset.uri, type, name: asset.fileName || `${asset.type === "video" ? "video" : "photo"}-${i + 1}.${type.split("/")[1].replace("jpeg", "jpg").replace("quicktime", "mov")}` };
  });
}

export async function pickMedia(most: number): Promise<LocalFile[]> {
  // Android and iOS give a picker of their own here: no permission is asked for.
  const chosen = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ["images", "videos"], allowsMultipleSelection: true, selectionLimit: most, quality: 0.85 });
  return chosen.canceled ? [] : named(chosen.assets);
}

export async function takePhoto(): Promise<LocalFile[]> {
  const allowed = await ImagePicker.requestCameraPermissionsAsync();
  if (!allowed.granted) throw { message: "The camera is not allowed for this app." };
  const taken = await ImagePicker.launchCameraAsync({ mediaTypes: ["images"], quality: 0.85 });
  return taken.canceled ? [] : named(taken.assets);
}

export async function pickFiles(): Promise<LocalFile[]> {
  const chosen = await DocumentPicker.getDocumentAsync({ multiple: true, copyToCacheDirectory: true });
  return chosen.canceled ? [] : chosen.assets.map((one) => ({ uri: one.uri, name: one.name, type: one.mimeType || "application/octet-stream" }));
}
