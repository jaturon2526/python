# Inspire CLI Generator

[![CI](https://github.com/jaturon2526/python/actions/workflows/ci.yml/badge.svg)](https://github.com/jaturon2526/python/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/jaturon2526/python)](https://github.com/jaturon2526/python/releases/latest)

เครื่องมือบน Windows สำหรับรันงาน **Quadient Inspire Designer** แบบ batch: อ่านค่าจาก `config.yaml`
สร้างชุดคำสั่ง InspireCLI / InspirePSCLI แล้วสั่งรันทีเดียวหลายงาน ไม่ต้องเปิด Designer รันทีละงานด้วยมือ
สร้างด้วย Python 3.14

- **หน้าจอ desktop** แก้ config, กด Generate และดู log สด มีให้เลือกสองแบบ: Tk (CustomTkinter, ค่าเริ่มต้น) และ Qt (PySide6)
- **โหมด CLI** ไม่เปิดหน้าจอ ใช้กับ script หรือ Task Scheduler ได้ โดยใช้ `config.yaml` ไฟล์เดียวกับหน้าจอ
- Inputs / Param Inputs / Outputs / Cacher / External Workflows / External Tools / Formatters (PSCLI)
  แก้ทีละแถวได้ในหน้าจอ อ่านรายการ parameter จากไฟล์ `.wfd` ได้ และทดสอบ Formatter ได้
- เชื่อมต่อ ICM: เลือก branch และ approval state ได้ รหัสผ่านใน config.yaml ถูกเข้ารหัส (`ENC2:` AES-GCM)
- แจกเป็น exe ได้ ไม่ต้องลง Python (ดาวน์โหลดจากหน้า [Releases](https://github.com/jaturon2526/python/releases))
- มีตัว CLI สำหรับ Linux (ไม่มีหน้าจอ) ในหน้า Releases ด้วย

## สารบัญ

- [ติดตั้ง](#ติดตั้ง)
- [วิธีใช้งาน](#วิธีใช้งาน)
- [ไฟล์ตั้งค่า](#ไฟล์ตั้งค่า)
- [โครงสร้างโปรเจกต์](#โครงสร้างโปรเจกต์)
- [พัฒนาต่อ](#พัฒนาต่อ)
- [CI และความปลอดภัย](#ci-และความปลอดภัย)
- [ขั้นตอนออก release](#ขั้นตอนออก-release)
- [สแกน SonarQube](#สแกน-sonarqube)
- [ที่มา](#ที่มา)

คู่มือผู้ใช้ฉบับเต็มอยู่ที่ [MANUAL.md](MANUAL.md) และในโปรแกรม (ปุ่ม User Manual → [manual/index.html](manual/index.html))

## ติดตั้ง

### แบบ exe (ไม่ต้องมี Python)

1. ดาวน์โหลด `InspireCliGenerator-vX.Y.Z.zip` จากหน้า [Releases](https://github.com/jaturon2526/python/releases/latest)
2. แตกไฟล์ไว้ในโฟลเดอร์ที่เขียนไฟล์ได้ จะได้ `InspireCliGenerator.exe`, `InspireCliGenerator-cli.exe` และ `_internal\`
   (`_internal\` ต้องอยู่ข้าง exe เสมอ)
3. copy `config\config.example.yaml` เป็น `config\config.yaml` แล้วเปิด `InspireCliGenerator.exe` เพื่อแก้ค่า

### แบบ CLI บน Linux (ไม่มีหน้าจอ)

```bash
tar -xzf InspireCliGenerator-cli-linux-vX.Y.Z.tar.gz
cd InspireCliGenerator-cli-linux
cp config/config.example.yaml config/config.yaml   # แก้ค่าให้เป็น path ของ Linux
./InspireCliGenerator-cli config/config.yaml        # หรือ ./run_inspirecli.sh
```

- ต้องมี InspireCLI / InspirePSCLI ตัว Linux ใน config ใส่ path เต็มของไฟล์ (ไม่มี `.exe` ก็ได้)
- path ทุกตัวใน config.yaml ต้องเป็นแบบ Linux (`/data/...`) ไม่ใช่ `C:\...`
- External Tools รันผ่าน `/bin/sh` แทน cmd.exe คำสั่ง cmd / PowerShell ของ Windows ใช้ไม่ได้
- build บน ubuntu-22.04 ใช้ได้กับ Linux ที่ glibc 2.35 ขึ้นไป (ดูด้วย `ldd --version`)
- แก้ config ด้วยหน้าจอบน Windows แล้ว copy ไปได้ แต่ต้องเปลี่ยน path ก่อน และ copy `secret.key` ไปด้วยถ้ามีรหัสผ่านที่เข้ารหัส

### แบบรันจากโค้ด

```powershell
git clone https://github.com/jaturon2526/python.git inspire-cli-generator
cd inspire-cli-generator
pip install -r requirements.txt
copy config\config.example.yaml config\config.yaml
python main.py
```

ต้องใช้ Python จาก [python.org](https://www.python.org/downloads/) (มี `tkinter` มาด้วย)

## วิธีใช้งาน

```powershell
python main.py                       # เปิดหน้าจอตาม "gui" ใน app_state.json (ค่าเริ่มต้น tk)
python main.py --qt                  # เปิดหน้าจอ Qt (--tk = หน้าจอ Tk) ไม่สนค่าใน app_state.json
python main.py config/config.yaml    # รันแบบ CLI ไม่เปิดหน้าจอ
python main.py --cli config/config.yaml   # เหมือนบรรทัดบน
python main.py --version             # แสดงเวอร์ชัน
```

ไฟล์ช่วยรันบน Windows:

| ไฟล์ | ทำอะไร |
| --- | --- |
| `run_gui.bat` | เปิดหน้าจอ |
| `run_gui_qt.bat` | เปิดหน้าจอ Qt |
| `run_inspirecli.bat` / `.sh` | รันแบบ CLI ด้วย `config\config.yaml` ใช้ `dist\InspireCliGenerator-cli.exe` ถ้ามี ไม่มีก็ใช้ `python main.py` เขียนผลลง `execution_log.txt` |

exe ใช้แบบเดียวกัน: `InspireCliGenerator.exe` = หน้าจอ, `InspireCliGenerator-cli.exe config\config.yaml` = CLI

โหมด CLI ต้องระบุ path ของไฟล์ config เสมอ ถ้าไม่ระบุจะแจ้ง error และจบด้วย exit code 2
ถ้าระบุ path แต่ไม่มีไฟล์จะจบด้วย exit code 1 โปรแกรมจะไม่ไปหา config.yaml ที่อื่นแทน

**เลือกหน้าจอเริ่มต้น:** แก้ `"gui"` ใน `app_state.json` (โฟลเดอร์ที่เปิดโปรแกรม ไฟล์เดียวกับที่จำ config ล่าสุด)

```json
{
  "gui": "qt",
  "last_config_path": "..."
}
```

`"tk"` หรือไม่ใส่ = หน้าจอ Tk, `"qt"` = หน้าจอ Qt ถ้ายังไม่มี key นี้ โปรแกรมจะเขียน `"gui": "tk"` ให้เอง
และไม่เปลี่ยนค่าที่ตั้งไว้แล้ว ถ้าเลือก `"qt"` แต่เครื่องนั้นไม่มี PySide6 จะเปิดหน้าจอ Tk แทน

## ไฟล์ตั้งค่า

| ไฟล์ | หมายเหตุ |
| --- | --- |
| `config/config.example.yaml` | template ที่อยู่ใน git |
| `config/config.yaml` | config จริงของแต่ละเครื่อง (host / user / password) **ไม่อยู่ใน git** |
| `config/secret.key` | key เข้ารหัสรหัสผ่าน สร้างให้อัตโนมัติตอน Save ครั้งแรก **ห้าม commit ห้ามลบ** (ลบแล้วรหัสผ่านเดิมถอดไม่ได้) |
| `app_state.json` | จำ config ล่าสุด, หน้าจอที่เลือก, ส่วนที่พับ/กางไว้ **ไม่อยู่ใน git** |
| `job-config/*.job` | ตัวอย่างไฟล์ job ของ InspireCLI — Address / Token ของ Quadient Cloud เว้นว่างไว้ ใส่ของตัวเองก่อนใช้ |

โครง `config.yaml`:

```yaml
settings: {...}
tools: {...}
app: {...}
path: {...}
database: {...}
icm: {...}
parameters:
  inputs: {...}
  paramInputs: [...]
  outputs: [...]
```

ค่าแบบ `${path.input}` จะถูกแทนด้วยค่าจริงตอนกด Generate เท่านั้น ตอนแก้และบันทึกในหน้าจอจะเก็บ placeholder ไว้ตามเดิม
กด Generate แล้วโปรแกรมจะบันทึกฟอร์มลง config.yaml ให้ก่อนเสมอ

## โครงสร้างโปรเจกต์

```text
main.py                      entry point: เปิดหน้าจอ หรือรัน CLI
inspirecli/
  app_config.py              dataclasses ของ config
  config_loader.py           โหลด YAML + แทนค่า ${a.b.c}
  inspire_service.py         สร้างและรันคำสั่ง InspireCLI (argv list ไม่ผ่าน shell)
  pscli_dispatch.py          รันคำสั่ง InspirePSCLI (Formatters)
  ips_client.py              คุยกับ IPS
  external_tools.py          รัน External Tools ที่ผู้ใช้เขียนใน config
  encryption.py              เข้ารหัส / ถอดรหัสรหัสผ่าน
  runner.py                  logic ของ Generate ที่ CLI และหน้าจอใช้ร่วมกัน
  cli.py                     โหมด CLI
  gui.py, gui_*.py           หน้าจอ Tk (CustomTkinter)
  gui_qt/                    หน้าจอ Qt (PySide6) ช่องและการทำงานเหมือนหน้าจอ Tk
  ui_core/                   ส่วนที่ทั้งสองหน้าจอใช้ร่วมกัน ไม่ import Tk/Qt:
                             form_model, config_document, session, display, icons
  assets/app.ico             icon โปรแกรม (สร้างจาก ui_core/icons.py)
config/config.example.yaml   template ของ config
job-config/*.job             ตัวอย่างไฟล์ job
manual/                      คู่มือในโปรแกรม (HTML + ภาพ)
tests/                       pytest (Qt tests รันแบบ offscreen)
build_exe.bat / .spec        build exe ด้วย PyInstaller
cli_main.py                  entry ของ CLI บน Linux (build_cli_linux.spec, build ใน CI)
CLAUDE.md                    กติกาโปรเจกต์: แก้หน้าจอต้องแก้ทั้ง Tk และ Qt พร้อมกัน + แผนที่ไฟล์คู่กัน
```

## พัฒนาต่อ

```powershell
pip install -r requirements.txt -r requirements-dev.txt
pre-commit install                   # กัน commit secret / config จริงโดยไม่ตั้งใจ

python -m ruff check .
python -m pytest -q
python -m pip_audit -r requirements.txt -r requirements-dev.txt
```

- แก้หน้าจอ (ช่อง ปุ่ม dialog ข้อความ log) ต้องแก้ทั้งหน้าจอ Tk และ Qt ใน change เดียวกัน พร้อม test ของทั้งสอง
  ส่วนที่ไม่ใช่การวาดหน้าจอให้อยู่ใน `inspirecli/ui_core/` — รายละเอียดใน [CLAUDE.md](CLAUDE.md)
- build exe: `build_exe.bat` (ปิดโปรแกรมก่อน) ได้ `dist\InspireCliGenerator.exe`, `dist\InspireCliGenerator-cli.exe`
  และ `dist\_internal\` ก่อนแจกให้ลบ `dist\config\config.yaml` และ `secret.key` ออก
- Conventional Commits: `feat(...)`, `fix(...)`, `docs:`, `refactor:`, `test:`, `ci:`, `chore:`
- ห้าม commit `config.yaml`, `secret.key`, `app_state.json`

## CI และความปลอดภัย

`.github/workflows/ci.yml` รันทุก push ขึ้น `main`, ทุก Pull Request และทุก tag `v*`:

| Job | ทำอะไร |
| --- | --- |
| Secret scan | gitleaks สแกน history ทั้งหมด ตามกฎใน `.gitleaks.toml` (มีกฎจับ `password:` plaintext ใน YAML เพิ่ม) |
| Lint + tests | `ruff check .` และ `pytest` บน Linux (Qt แบบ offscreen) |
| Dependency audit | `pip-audit` ตรวจ library ใน requirements กับฐานข้อมูลช่องโหว่ (CVE) ถ้าเจอจะไม่ build exe — แก้โดยขยับเวอร์ชันใน requirements |
| Build Windows exe | เฉพาะ tag `v*` หรือกด "Run workflow" — tag ต้องตรงกับ `__version__` (มีแค่ `config.example.yaml` ไม่มี config จริง / secret.key) |
| Build Linux CLI | เฉพาะ tag `v*` หรือกด "Run workflow" — build `InspireCliGenerator-cli` ด้วย `build_cli_linux.spec` บน ubuntu-22.04 ทดสอบรันจริง (`--version`, ไม่ใส่ path = exit 2) แล้วทำเป็น tar.gz |
| GitHub Release | เฉพาะ tag `v*` — zip โปรแกรม (Windows) + tar.gz (Linux CLI) แล้วสร้างหน้า Release ข้อความมาจาก changelog ใน `MANUAL.md` ตามด้วย commit ตั้งแต่ tag ก่อนหน้า แยก Features / Fixes / Other |

นอกจากนี้ GitHub เปิดไว้: **Dependabot** (แจ้งเตือน + เปิด PR อัปเดต library ที่มีช่องโหว่), **CodeQL**
(สแกนโค้ด Python) และ **secret scanning + push protection**

## ขั้นตอนออก release

```powershell
python -m ruff check .
python -m pytest -q
python -m pip_audit -r requirements.txt -r requirements-dev.txt   # ต้องขึ้น "No known vulnerabilities found"

# 1. bump inspirecli/__init__.py -> __version__ = "X.Y.Z"
# 2. เพิ่ม "- **X.Y.Z — ...**" ใน changelog ของ MANUAL.md (หัวข้อ 9) = ข้อความหน้า Release
# 3. แก้เวอร์ชันและวันที่ใน manual/index.html (chip ด้านบน + footer)
git add inspirecli/__init__.py MANUAL.md manual/index.html   # ระบุไฟล์ทีละไฟล์ ห้าม git add .
git commit -m "chore: release X.Y.Z"
git tag vX.Y.Z
git push origin main vX.Y.Z
```

run ของ tag จะ build exe และ Linux CLI แล้วสร้าง Release ให้ → ดาวน์โหลด `InspireCliGenerator-vX.Y.Z.zip` (Windows)
และ `InspireCliGenerator-cli-linux-vX.Y.Z.tar.gz` (Linux) จากหน้า Releases

กติกา

- เลขเวอร์ชัน: fix = Z+1, feature ใหม่ = Y+1 (Z=0)
- **tag ที่ push ไปแล้วไม่แก้/ไม่ลบ** ถ้าพลาดให้ออกเวอร์ชันใหม่ (เช่น v1.17.0 → v1.17.1)
- งานใหญ่ทำบน branch แยก ทดสอบจนเสร็จแล้ว `git merge --ff-only` กลับ `main` ก่อนออก release

## สแกน SonarQube

ค่าโปรเจกต์อยู่ใน `sonar-project.properties` (project key `inspire-cli-generator`) เครื่องมือมาจาก
`requirements-dev.txt` (`pysonar`, `pytest-cov`) server อยู่ที่ `http://localhost:9000`

```powershell
$env:SONAR_HOST_URL = "http://localhost:9000"
$env:SONAR_TOKEN = Read-Host "Sonar token" -MaskInput     # ห้ามใส่ token ในไฟล์หรือ commit

python -m pytest -q --cov=inspirecli --cov-report=xml      # สร้าง coverage.xml ให้ Sonar อ่าน
pysonar 2>&1 | Tee-Object .scannerwork\pysonar.log
```

แล้วดูผลที่ `http://localhost:9000/dashboard?id=inspire-cli-generator` แท็บ **New Code** ต้องผ่าน quality gate
(new issues = 0, coverage ≥ 80%, duplications ≤ 3%)

ดึงรายการ issue ลงไฟล์ (ไฟล์ไม่มี token):

```powershell
$h = @{ Authorization = "Bearer $env:SONAR_TOKEN" }
Invoke-RestMethod -Headers $h "$env:SONAR_HOST_URL/api/issues/search?componentKeys=inspire-cli-generator&resolved=false&ps=500" |
    ConvertTo-Json -Depth 10 | Set-Content .scannerwork\sonar_issues.json -Encoding utf8
```

กติกา

- token ใช้แบบ **Project Analysis Token** ของ `inspire-cli-generator` เท่านั้น
- ห้ามกด Won't fix / False positive หรือใส่ `# NOSONAR` โดยไม่เขียนเหตุผลไว้ในโค้ด
  (ตอนนี้มี 2 จุด: `ips_client._base_url` - IPS ให้ /metrics แค่ HTTP, `encryption._decrypt_legacy_cbc` - อ่านค่า `ENC:` แบบเก่าเพื่อแปลงเป็น `ENC2:`)

## ที่มา

พอร์ตมาจากเวอร์ชัน Kotlin / Spring Boot (ซึ่งพอร์ตมาจาก Groovy อีกที) โดยเปลี่ยน Web UI เป็นหน้าจอ desktop
`config.yaml` และไฟล์ `.job` ใช้ schema เดิมทุกประการ และการ quote argument ตอนสร้างคำสั่ง InspireCLI
คงพฤติกรรมเดิมทุกตัวอักษร (ดูหมายเหตุใน `inspire_service.py`)

| Kotlin เดิม | Python |
| --- | --- |
| `Main.kt` | `main.py` + `inspirecli/cli.py` |
| `WebServer.kt` + `ConfigController.kt` + `static/index.html` | `inspirecli/gui.py`, `inspirecli/gui_qt/` |
| `config/AppConfig.kt` | `inspirecli/app_config.py` |
| `config/ConfigLoader.kt` | `inspirecli/config_loader.py` |
| `service/InspireService.kt` | `inspirecli/inspire_service.py` |
| `service/OutputFileType.kt` | `inspirecli/output_file_type.py` |
