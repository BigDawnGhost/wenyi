import { registerPerformanceTests } from "../../../packages/ui/tests/e2e/proofreading-performance";
import { openApp } from "../../../packages/ui/tests/e2e/app";

registerPerformanceTests((page, options) => openApp(page, options));
