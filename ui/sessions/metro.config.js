/* `chat-ui` is a folder beside this one, linked into node_modules. Metro has to watch it, and to
 * find React and React Native here for it: it brings none of its own. */

const { getDefaultConfig } = require("expo/metro-config");
const path = require("path");

const config = getDefaultConfig(__dirname);
config.watchFolders = [...(config.watchFolders || []), path.resolve(__dirname, "../chat-ui")];
config.resolver.nodeModulesPaths = [path.resolve(__dirname, "node_modules")];

module.exports = config;
