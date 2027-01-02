"""Сборка установщика в отдельном каталоге. См. README.md рядом со скриптом."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import zipfile

from PIL import Image, ImageDraw
from notices import write_notices

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
CSC=Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
RUNTIME_URL="https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip"
LIC_URL="https://raw.githubusercontent.com/nodejs/node/v24.15.0/LICENSE"
VERSION=runpy.run_path(str(ROOT/"review/version.py"))["VERSION"]
ASSEMBLY = (
    'using System.Reflection;\n[assembly:AssemblyTitle("Сверка")]\n'
    '[assembly:AssemblyProduct("Сверка")]\n'
    f'[assembly:AssemblyVersion("{VERSION}.0")]\n'
    f'[assembly:AssemblyInformationalVersion("{VERSION}")]\n'
)


def digest(file):
    h=hashlib.sha256()
    with file.open("rb") as stream:
        for block in iter(lambda:stream.read(1024*1024),b""):h.update(block)
    return h.hexdigest()


def acquire(path,url,expected):
    if not path.exists():
        subprocess.run(["curl.exe","-q","-fsSL","--proto","=https","--proto-redir","=https",
                        "--max-time","240","-o",str(path),url],check=True)
    if digest(path)!=expected:raise ValueError("Другая версия файла "+str(path))


def copy(src,dest):
    dest.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(src,dest)


def icon(path):
    # Геометрия знака из frontend/public/assets/mark.svg.
    image=Image.new("RGBA",(576,576))
    d=ImageDraw.Draw(image)
    d.rounded_rectangle((16,96,400,560),96,fill="#87b8ff")
    d.rounded_rectangle((128,16,560,496),96,fill="#2857d6")
    for pts in [[(14,11),(28,11)],[(14,16),(21,16)],[(17,22),(20,25),(28,17)]]:
        d.line([(x*16,y*16)for x,y in pts],fill="white",width=42,joint="curve")
        for x,y in pts:d.ellipse((x*16-21,y*16-21,x*16+21,y*16+21),fill="white")
    image.save(path,sizes=[(n,n) for n in (16,20,24,32,40,48,64,96,128,256)])


def compile_cs(src,dest,ico,refs=(),res=(),extras=()):
    args=[str(CSC),"/nologo","/optimize+","/codepage:65001","/target:winexe","/platform:x64",
          "/out:"+str(dest),"/win32icon:"+str(ico),"/win32manifest:"+str(HERE/"app.manifest")]
    args+=["/r:"+str(r)+".dll" for r in ("System.Windows.Forms","System.Drawing",*refs)]
    args+=["/resource:"+str(f)+","+alias for f,alias in res]
    subprocess.run(args+[str(HERE/src),*map(str,extras)],check=True)


def python_runtime(tools,rt):
    archive=tools/"python314.zip"
    acquire(archive,RUNTIME_URL,"52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964")
    with zipfile.ZipFile(archive) as z:
        z.extractall(rt)
    site=rt/"Lib/site-packages"
    (rt/"python314._pth").write_text("python314.zip\n.\nLib/site-packages\nLib/site-packages/win32\nLib/site-packages/win32/lib\n","ascii")
    wheels=tools/"wheels314"
    req=json.loads((HERE/"wheels.json").read_bytes())
    common=["--only-binary=:all:","--platform","win_amd64","--python-version","3.14","--implementation","cp","--abi","cp314","--no-deps"]
    pip=[sys.executable,"-m","pip","--disable-pip-version-check"]
    if not all((wheels/name).exists() for name in req):
        subprocess.run(pip+["download",*common,"--dest",str(wheels),"-r",str(HERE/"runtime-requirements.txt")],check=True)
    for name,value in req.items():
        if digest(wheels/name)!=value:raise ValueError(name)
    with tempfile.TemporaryDirectory(dir=tools) as temporary:
        pkgs=Path(temporary)/"packages"
        subprocess.run(pip+["install",*common,"--no-index","--no-compile","--target",str(pkgs),
                            *[str(wheels/f)for f in req]],check=True,stdout=subprocess.DEVNULL)
        for f in pkgs.rglob("*"):
            rel=f.relative_to(pkgs)
            if (not f.is_file() or rel.parts[0] in {"adodbapi","bin","pythonwin","win32com","win32comext",
                    "isapi","PyWin32.chm","pywin32.pth","pythoncom.py","pywin32_system32","pypdfium2_cli"}
                    or set(rel.parts)&{"tests","Demos","test","__pycache__","include","libs","scripts"}
                    or f.name in {"direct_url.json","RECORD"} or f.suffix in {".exe",".pyc",".pdb"}):continue
            if rel.parts[0]=="win32" and f.suffix==".pyd" and f.stem not in {
                "win32api","win32event","win32job","win32crypt","win32security","win32process",
                "win32file","win32gui","win32pipe","win32profile","win32console"}:continue
            copy(f,site/rel)
        copy(pkgs/"pywin32_system32/pywintypes314.dll",rt/"pywintypes314.dll")


def node_runtime(tools,app):
    node=Path(shutil.which("node"))
    if digest(node)!="3331e1ffe19874215472217c5e94f5a0c6d8e18c4ac7111d3937aa0ad5e9b4a5":
        raise RuntimeError("Нужен официальный node.exe 24.15.0 x64")
    copy(node,app/"runtime/node.exe")
    acquire(tools/"NODE-LICENSE.txt",LIC_URL,"4573185d56580da2b890ba34a85a409257640f1c5632eade4300137266194d18")
    copy(tools/"NODE-LICENSE.txt",app/"runtime/NODE-LICENSE.txt")
    # Берём только зависимости, зафиксированные lock-файлом.
    packages=json.loads((ROOT/"package-lock.json").read_bytes())["packages"]
    for folder in packages:
        if not folder or not folder.startswith("node_modules/"):continue
        if folder.startswith("node_modules/@node-llama-cpp/") and folder!="node_modules/@node-llama-cpp/win-x64":continue
        base=ROOT/folder
        if not base.exists():continue
        if json.loads((base/"package.json").read_bytes()).get("version")!=packages[folder]["version"]:raise ValueError(folder)
        for d,dirs,files in os.walk(base):
            dirs[:]=[f for f in dirs if f not in {"node_modules",".git","__tests__","test","tests","docs","examples"}]
            for f in files:
                src=Path(d)/f
                rel=src.relative_to(base).as_posix()
                if folder=="node_modules/node-llama-cpp" and not rel.startswith((
                    "dist/","LICENSE","package.json","llama/grammars/","llama/llama.cpp.info.json",
                    "llama/binariesGithubRelease.json","llama/package.json")):continue
                if f.endswith((".d.ts",".map",".tsbuildinfo",".log",".ps1",".cmd")) or f.lower()=="readme.md":continue
                if src.is_symlink() or src.suffix.lower() in (".exe",".env"):raise ValueError(src)
                copy(src,app/folder/rel)
    if not (app/"node_modules/@node-llama-cpp/win-x64/bins/win-x64/llama-addon.node").exists():
        raise ValueError("Нет CPU-движка x64")


def stage(tools,app):
    app.mkdir(parents=True,exist_ok=False)
    python_runtime(tools,app/"runtime")
    node_runtime(tools,app)
    for f in ("run.py","models.json","package.json"):
        copy(ROOT/f,app/f)
    for pattern in ["review/*.py","review/*.mjs","review/roles.json", "review/legal_data.json","examples/*.json","frontend/dist/**/*",
                    "review/tessdata/*.traineddata","review/tessdata/LICENSE","review/tessdata/README.md",
                    "evaluation/*.json","evaluation/v*/**/*.json","evaluation/stage9/current-results.json",
                    "evaluation/defense/combined-z.json","evaluation/defense/metrics.json"]:
        for f in ROOT.glob(pattern):
            if f.is_file():copy(f,app/f.relative_to(ROOT))
    if not (app/"frontend/dist/index.html").exists():raise RuntimeError("Соберите frontend")
    copy(HERE/"desktop.py",app/"desktop.py")
    write_notices(app,ROOT)
    (app/"sverka.id").write_text("SverkaDesktop-v1","ascii")
    (app/"version.txt").write_text(VERSION,"ascii")
    print("Файлы подготовлены.",flush=True)


def pack(app,out,ico):
    if (app/"version.txt").read_text("ascii") != VERSION:
        raise ValueError("Повторите подготовку файлов для текущей версии Сверки.")
    metadata = out/"AssemblyInfo.cs"
    metadata.write_text(ASSEMBLY, encoding="utf-8")
    compile_cs("Launcher.cs",app/"Sverka.exe",ico,extras=[metadata])
    compile_cs("Uninstall.cs",app/"Uninstall.exe",ico,extras=[metadata])
    zipfile_path=out/"payload.zip"
    with zipfile.ZipFile(zipfile_path,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=5) as z:
        for f in sorted(app.rglob("*")):
            if not f.is_file():continue
            rel=f.relative_to(app)
            if rel.parts[0]=="models" or set(rel.parts)&{"__pycache__","instance",".git",".venv",".runs"} or f.name in {"profile.txt","installed.txt"}:
                raise RuntimeError("Обнаружены посторонние данные "+str(rel))
            if f.name.startswith('.env') or f.suffix.lower() in (".sqlite3",".db",".dpapi",".gguf",".pyc",".svb",".key",".pem"):
                raise RuntimeError(rel)
            z.write(f,rel.as_posix())
    print("Размер архива",zipfile_path.stat().st_size,"байт",flush=True)


def setup(out,ico):
    z=out/"payload.zip"
    with zipfile.ZipFile(z) as archive:
        if archive.read("version.txt").decode("ascii") != VERSION:
            raise ValueError("Версия архива расходится с версией установщика.")
    config=out/"Version.cs"
    config.write_text(ASSEMBLY +
                      'static class Build { public const string Version="'+VERSION+'"; public const string Digest="'+digest(z)+'"; }',"utf8")
    wpf=CSC.parent/"WPF"
    exe=out/"Sverka-Setup.exe"
    compile_cs("Setup.cs",exe,ico,refs=["Microsoft.CSharp","System.IO.Compression","System.Web.Extensions","System.Xaml",
              wpf/"WindowsBase",wpf/"PresentationCore",wpf/"PresentationFramework"],
              res=[(z,"payload"),(HERE/"Wizard.xaml","wizard"),(ROOT/"models.json","models")],
              extras=[config,HERE/"Install.cs"])
    print(exe,exe.stat().st_size,digest(exe))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out",type=Path)
    cli.add_argument("--step",choices=["stage","pack","setup","all"],default="all")
    args=cli.parse_args()
    out=args.out.resolve()
    out.mkdir(parents=True,exist_ok=True)
    tools=out/"toolchain"
    tools.mkdir(exist_ok=True)
    app=out/"payload"
    ico=out/"Sverka.ico"
    icon(ico)
    if args.step in ("stage","all"):stage(tools,app)
    if args.step in ("pack","all"):pack(app,out,ico)
    if args.step in ("setup","all"):setup(out,ico)
