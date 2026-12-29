"""Точка входа локального профиля. Запускается только вместе с упакованным рантаймом."""
from pathlib import Path
import os
import sys

APP = Path(__file__).resolve().parent
DATA = APP.parent
RUNTIME = APP / "runtime"
if Path(sys.executable).resolve().parent != RUNTIME:
    raise RuntimeError("Для запуска из исходников используйте run.py")
os.environ.pop("DISPUTA_API_KEY", None)
os.environ.pop("NODE_OPTIONS", None)
os.environ.pop("NODE_PATH", None)
os.environ["PATH"] = os.pathsep.join([str(RUNTIME), os.path.join(os.environ["SystemRoot"], "System32"), os.environ["SystemRoot"]])
sys.path.insert(0, str(APP))
from review import llm
from run import main

# Отдельный профиль поставки. Менять каталог весов, не меняя базовый алгоритм оценки.
def model_path(model_id):
    return DATA / "models" / (llm.MODELS[model_id]["name"]+"-Q4_K_M.gguf")

llm.model_path = model_path
if os.environ.get("SVERKA_MODEL")=="rules":
    llm.available = lambda: False

if __name__=="__main__":
    if "--course" in sys.argv:
        raise SystemExit("Внешние провайдеры в настольной поставке отключены.")
    if "--db" not in sys.argv:
        sys.argv.extend(("--db",str(DATA/"instance"/"reviews.sqlite3")))
    main()
