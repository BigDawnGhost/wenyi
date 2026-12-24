/** Canonical interface messages: one module per interface area, merged here. Keys are shared by every locale. */
import legacy from "./legacy";
import shell from "./shell";
import overview from "./overview";
import eventLog from "./eventLog";
import workbench from "./workbench";
import library from "./library";
import exportView from "./exportView";
import projectConfig from "./projectConfig";
import globalSettings from "./globalSettings";

const messages = {
  ...legacy,
  ...shell,
  ...overview,
  ...eventLog,
  ...workbench,
  ...library,
  ...exportView,
  ...projectConfig,
  ...globalSettings,
};

export default messages;
