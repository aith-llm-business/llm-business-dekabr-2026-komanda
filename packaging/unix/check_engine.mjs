// Проверяем тот же пакет и способ запуска, что использует рабочий процесс.
import {join} from "node:path";
import {pathToFileURL} from "node:url";
import {readFileSync} from "node:fs";
import {availableParallelism} from "node:os";

const root = process.argv[2];
const entry = pathToFileURL(join(root, "node_modules/node-llama-cpp/dist/index.js"));
const {getLlama} = await import(entry.href);
const gpu = process.platform === "darwin" && process.arch === "arm64" ? "metal" : false;
const source = readFileSync(join(root, "review/worker.mjs"), "utf8");
if (!source.includes(gpu ? "gpu: 'metal'" : "gpu: false")) throw new Error("Не совпал тип движка");
const llama = await getLlama({gpu, build: "never", skipDownload: true, progressLogs: false});
console.log("llama.cpp OK", process.arch, llama.gpu);
console.log("Логических процессоров", availableParallelism(), "Устройства", await llama.getGpuDeviceNames());
await llama.dispose();
