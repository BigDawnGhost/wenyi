import { registerPerformanceTests } from "../../../../packages/ui/tests/e2e/proofreading-performance";
import { openDesktop } from "./desktop";

registerPerformanceTests((page, options) => openDesktop(page, options));
