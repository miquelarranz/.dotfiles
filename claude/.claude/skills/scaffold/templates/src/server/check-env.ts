import { loadConfig } from "./config";

// Run before dev/start so a missing variable stops the process with a clear message.
try {
  loadConfig();
} catch (error) {
  console.error(error instanceof Error ? error.message : error);
  process.exit(1);
}
