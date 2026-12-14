# inspire-cli-generator (Python)

เวอร์ชัน Python ของ `inspire-cli-generator` (เดิมเป็น Kotlin/Spring Boot ซึ่งพอร์ตมาจาก Groovy อีกที) —
เครื่องมือที่สร้างชุดคำสั่ง InspireCLI จาก `config.yaml` แล้วสั่งรัน Quadient Inspire Designer แบบ batch
พร้อม **GUI แบบ desktop** (ไม่ต้องเปิด browser/รัน web server เหมือนเวอร์ชัน Kotlin เดิม)

## 1. โครงสร้างเดิม (Kotlin) ทำอะไรบ้าง

| ไฟล์เดิม (Kotlin) | หน้าที่ | พอร์ตไปเป็น |
|---|---|---|
| `Main.kt` | CLI entry point: โหลด config → build คำสั่งต่อ output → เขียนลง batch file → รัน InspireCLI | `main.py` + `inspirecli/cli.py` |
| `WebServer.kt` + `ConfigController.kt` + `static/index.html` | Spring Boot web server + REST API + หน้าเว็บสำหรับแก้ config/กด Generate/ดู log | `inspirecli/gui.py` (desktop GUI, ไม่มี web server) |
| `config/AppConfig.kt` | data class ของ config ทั้งหมด | `inspirecli/app_config.py` (Python dataclasses) |
| `config/ConfigLoader.kt` | โหลด YAML + resolve `${a.b.c}` placeholder | `inspirecli/config_loader.py` |
| `service/InspireService.kt` | build argument list + รัน process จริง | `inspirecli/inspire_service.py` |
| `service/OutputFileType.kt` | enum `OutputFileType`/`DataOutputFileType` | `inspirecli/output_file_type.py` |
| (ไม่มี — เป็นของใหม่) | รวม logic การ generate ที่ `Main.kt`/`ConfigController` ทำซ้ำกันสองที่ ให้เหลือจุดเดียว | `inspirecli/runner.py` |

`config/config.yaml` และ `job-config/*.job` **ใช้ไฟล์เดิมได้เลยไม่ต้องแก้** — InspireCLI อ่านไฟล์ `.job`
ตรงๆ ไม่ผ่านโค้ดเรา และ schema ของ `config.yaml` เหมือนเดิมทุกประการ (ดูข้อ 3)

## 2. สิ่งที่เปลี่ยนไปจากเวอร์ชัน Kotlin (และทำไม)

1. **GUI เปลี่ยนจาก Web UI (Spring Boot + browser) เป็น Desktop GUI (CustomTkinter).**
   ตามที่เลือกไว้ — ได้แอปแบบหน้าต่างเดียว ไม่ต้องเปิด browser ไม่ต้องมี server แยก รันบนเครื่อง user
   ได้เลยเหมือนโปรแกรม desktop ทั่วไป

2. **หน้า GUI แก้ config ตาม schema จริง ไม่ใช่ generic key-value เหมือนของเดิม.**
   Web UI เดิม (`index.html` + `ConfigController.addParameter/deleteParameter`) แก้ค่าใน
   top-level `parameters` map แบบ generic (`name -> value` อะไรก็ได้) ซึ่ง**ไม่ตรงกับโครงสร้างจริง**ที่
   `generateOutput()`/`Main.kt` ใช้งาน (`parameters.inputs` / `parameters.paramInputs` /
   `parameters.outputs`) — แก้ parameter ผ่านหน้าเว็บเดิมจึงไม่ส่งผลอะไรกับการรัน generate จริงๆ (บั๊ก/
   ของที่ทำค้างไว้ในโปรเจกต์เดิม) เวอร์ชัน Python นี้แก้ตรงจุดนี้โดยให้ GUI แก้ **โครงสร้างจริง** ทั้งหมด:
   Settings / Tools / Path / ICM เป็นฟอร์มธรรมดา และ Inputs / Param Inputs / Outputs เป็นรายการที่
   เพิ่ม/ลบ/แก้ได้ทีละแถว ตรงกับสิ่งที่ Generate ใช้จริง 100%

3. **`app` และ `database` section ไม่มีช่องให้แก้ใน GUI** เพราะไม่มีโค้ดจุดไหนอ่านค่าพวกนี้เลย (ตรงกับที่
   README เดิมของ Kotlin ระบุไว้ใน "ข้อ 4") แต่ยังคง**อ่าน/เขียนกลับเข้า config.yaml เหมือนเดิมทุก
   ตัวอักษร** ไม่ได้ลบทิ้ง เผื่อมีเครื่องมืออื่นอ่าน config ไฟล์เดียวกัน

4. **แก้ config ผ่าน GUI จะเก็บ placeholder (`${path.input}`) ไว้เหมือนเดิม ไม่ resolve ทิ้ง** — เหมือนพฤติกรรม
   `ConfigController` เดิมที่อ่าน/เขียน YAML ดิบ (ไม่ผ่าน `ConfigLoader`) ตอนแก้ config ส่วน
   การ resolve `${a.b.c}` จะเกิดเฉพาะตอนกด **Generate** เท่านั้น (ผ่าน `config_loader.load()` เหมือน
   `ConfigLoader.load()` เดิม) ทำให้ config.yaml ยังอ่านง่ายและ DRY เหมือนเดิม

5. **กด Generate จะ auto-save ฟอร์มลง config.yaml ให้ก่อนเสมอ** กันเคสลืมกด Save แล้ว generate
   ด้วยค่าเก่าบนดิสก์ (เว็บเดิมไม่มีปัญหานี้เพราะปุ่ม add/edit/delete parameter เขียนไฟล์ทันทีอยู่แล้ว)

6. **Log ระหว่างรัน InspireCLI เป็นแบบ stream สด** (subprocess stdout ทีละบรรทัด) ไม่ใช่ inherit
   stdout ของ process แม่เหมือน Kotlin (ซึ่งใช้ได้เพราะมี console จริง) — เพราะ GUI desktop ไม่มี console
   ให้ inherit จึงอ่านทีละบรรทัดแล้วส่งเข้า log panel ของ GUI แบบ real-time แทน

7. **รองรับทั้ง CLI mode และ GUI mode ในไฟล์เดียว** (`main.py`) — ไม่ใส่ argument = เปิด GUI, ใส่ path
   config.yaml = รันแบบ headless เหมือน `run_inspirecli.bat/.sh` เดิม ไม่ต้อง build คนละตัวเหมือน
   Kotlin ที่ต้องเปลี่ยน `mainClass` ใน `build.gradle.kts` ระหว่าง CLI/Web mode

8. **quoting ของ argument ตอนสร้าง batch command และตอนรัน `InspireCLI.exe` คงพฤติกรรมเดิมทุก
   ตัวอักษร** (ดูหมายเหตุใน `inspire_service.py`) ด้วยเหตุผลเดียวกับ README เดิม: ระบบนี้วิ่งกับ
   InspireCLI จริงใน production ไม่อยากเปลี่ยนพฤติกรรมที่ไม่ได้ทดสอบระหว่างพอร์ตภาษา

## 3. Config: schema เดิมทุกประการ

`config/config.yaml` **ใช้ไฟล์เดิมจากเวอร์ชัน Kotlin ได้เลย** ไม่ต้องแก้ syntax หรือ key ใดๆ:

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

`config_loader.py` โหลด YAML ด้วย `PyYAML` แล้วเดินหาทุก string ที่มี `${a.b.c}` แทนที่ด้วยค่าจริงจาก
map เดียวกัน (พฤติกรรมเหมือน `ConfigLoader.kt` ทุกประการ รวมถึง `ConfigPlaceholderError` เมื่ออ้างอิง
key ที่ไม่มีจริง)

## 4. โครงสร้างโปรเจกต์

```
main.py                      entry point เดียว: ไม่ใส่ argument -> เปิด GUI, ใส่ path config -> รันแบบ CLI
inspirecli/
  app_config.py              dataclasses ของ config ทั้งหมด (เดิม AppConfig.kt)
  config_loader.py           โหลด + resolve YAML placeholder (เดิม ConfigLoader.kt)
  inspire_service.py         create_batch_command + run_production (เดิม InspireService.kt)
  output_file_type.py        OutputFileType / DataOutputFileType + resolve_output_type (เดิม OutputFileType.kt)
  runner.py                  รวม logic การ generate ที่ CLI และ GUI ใช้ร่วมกัน (ของใหม่)
  cli.py                     CLI entry point (เดิม Main.kt)
  gui.py, gui_*.py           หน้าจอเดิม CustomTkinter (แทน WebServer.kt/ConfigController.kt/index.html)
  ui_core/                   ส่วนที่ทุกหน้าจอใช้ร่วมกัน ไม่ import Tk/Qt: form_model (config <-> ช่องในฟอร์ม),
                             config_document (เปิด/บันทึก/เข้ารหัสรหัสผ่าน), session (Generate, Read from .wfd, Test Formatter),
                             display (สี log, ตัวกรอง dropdown, แถว -> config ฯลฯ), icons (ไอคอนปุ่ม + icon โปรแกรม วาดด้วย Pillow)
  gui_qt/                    หน้าจอ PySide6 (Qt) ครบทุกช่องเท่าหน้าจอเดิม อยู่ใน exe ด้วย เลือกด้วย "gui" ใน app_state.json
  assets/app.ico             icon โปรแกรม (สร้างจาก ui_core/icons.py)
CLAUDE.md                    กติกาของโปรเจกต์: แก้หน้าจอต้องแก้ทั้ง Tk และ Qt + แผนที่ไฟล์คู่กัน
config/config.yaml           ใช้ไฟล์เดิม
job-config/*.job             ใช้ไฟล์เดิม ไม่ต้องแก้
tests/                       pytest (พอร์ตจาก ConfigLoaderTest.kt / InspireServiceTest.kt)
requirements.txt             PyYAML, customtkinter, cryptography, Pillow, PySide6-Essentials
run_inspirecli.bat / .sh     รันแบบ CLI (เหมือนเดิม แค่เรียก python แทน java -jar)
run_gui.bat                  เปิด GUI (double-click ได้เลยบน Windows)
run_gui_qt.bat               เปิดหน้าจอใหม่ Qt (ต้องมี Python)
```

## 5. วิธีติดตั้ง / รัน

> **config.yaml ไม่อยู่ใน git แล้ว** (มี host/user/password ของแต่ละเครื่อง) — clone ใหม่ให้ copy จาก template ก่อน
> `copy config\config.example.yaml config\config.yaml` แล้วแก้ค่าใน GUI ได้เลย กด Save Config แล้วรหัสผ่านจะถูกเข้ารหัส
> (สร้าง `config/secret.key` ให้อัตโนมัติ — ห้าม commit ไฟล์นี้)
>
> แนะนำติดตั้ง pre-commit (กัน commit secret / config จริงโดยไม่ตั้งใจ):
> `pip install pre-commit && pre-commit install`

```bash
pip install -r requirements.txt      # PyYAML + customtkinter (ต้องมี Python 3.9+ ที่มี tkinter ติดมาด้วย
                                      # ปกติ python.org installer บน Windows มี tkinter ให้อยู่แล้ว)

python main.py                       # เปิด GUI
python main.py --qt                  # เปิดหน้าจอใหม่ Qt (--tk = หน้าจอเดิม) ไม่สนค่าใน app_state.json
python main.py config/config.yaml    # รันแบบ CLI/headless (ไม่เปิด GUI)

python -m pytest                     # รัน unit test ทั้งหมด
```

**เลือกหน้าจอที่เปิดเป็นค่าเริ่มต้น:** แก้ `"gui"` ใน `app_state.json` (ไฟล์เดียวกับที่จำ config ล่าสุด
อยู่ในโฟลเดอร์ที่รันโปรแกรม) ด้วยมือ ถ้ายังไม่มี key นี้ โปรแกรมจะเขียน `"gui": "tk"` ไว้บรรทัดแรกให้เองตอนเปิด
และไม่เปลี่ยนค่าที่ตั้งไว้แล้ว

```json
{
  "gui": "qt",
  "last_config_path": "..."
}
```

`"tk"` หรือไม่ใส่ = หน้าจอเดิม (CustomTkinter, ค่าเริ่มต้น), `"qt"` = หน้าจอใหม่ PySide6 ถ้าเลือก `"qt"`
แต่ที่นั้นไม่มี Qt (ยังไม่ได้ `pip install -r requirements.txt` หรือ exe รุ่นเก่าที่ build ก่อนรวม Qt)
จะเปิดหน้าจอเดิมแทน โปรแกรมจึงเปิดได้เสมอ exe ใน `dist\` (build จาก `build_exe.bat`) มีทั้งสองหน้าจอ
อ่าน `app_state.json` จากโฟลเดอร์ที่เปิด exe: ดับเบิลคลิก exe = `dist\app_state.json`,
ผ่าน `run_gui.bat` = `app_state.json` ของโปรเจกต์

หรือบน Windows ดับเบิลคลิก `run_gui.bat` (เปิด GUI) หรือ `run_inspirecli.bat` (รันแบบ batch/CLI
เหมือนเดิม) ก็ได้เช่นกัน

## CI (GitHub Actions) และการออก release

`.github/workflows/ci.yml` รันอัตโนมัติทุก push ขึ้น `main` และทุก Pull Request:

| Job | ทำอะไร |
|---|---|
| Secret scan | gitleaks สแกน history ทั้งหมด ตามกฎใน `.gitleaks.toml` (มีกฎจับ `password:` plaintext ใน YAML เพิ่ม) |
| Lint + tests | `ruff check .` (config ใน `ruff.toml`) และ `pytest` |
| Dependency audit | `pip-audit` ตรวจ library ใน `requirements.txt` และ `requirements-dev.txt` กับฐานข้อมูลช่องโหว่ (CVE) ถ้าเจอ run จะแดงและไม่ build exe — แก้โดยขยับเวอร์ชันใน requirements |
| Build Windows exe | เฉพาะเมื่อ push tag `v*` หรือกด "Run workflow" — สร้าง exe แล้วแนบเป็น Artifact (มีแค่ `config.example.yaml` ไม่มี config จริง/secret.key) |
| GitHub Release | เฉพาะ tag `v*` หลัง build ผ่าน — zip โฟลเดอร์โปรแกรมแล้วสร้างหน้า Release (เก็บถาวร ไม่หายใน 30 วันแบบ Artifact) ข้อความ Release สร้างอัตโนมัติ: รายการของเวอร์ชันนั้นใน changelog ของ `MANUAL.md` ตามด้วยรายการ commit ตั้งแต่ tag ก่อนหน้า แยกเป็น Features / Fixes / Other ตาม Conventional Commits |

### ขั้นตอนออก release (ทำแบบนี้ทุกครั้ง)

รันใน PowerShell บนเครื่อง dev เสมอ ห้ามสั่ง git จาก VM ของ Claude เพราะ VM ลบไฟล์ใน
โฟลเดอร์นี้ไม่ได้ และจะทิ้ง `.git/index.lock` ไว้

```powershell
cd G:\python-projects\inspire-cli-generator\python

python -m ruff check .       # ถ้ายังไม่มี ruff: pip install -r requirements-dev.txt
python -m pytest -q          # รันเทสต์ทั้งหมดรวม GUI ก่อน (ต้องผ่านทั้งหมด)
python -m pip_audit -r requirements.txt -r requirements-dev.txt   # ต้องขึ้น "No known vulnerabilities found"

# 1. bump inspirecli/__init__.py -> __version__ = "X.Y.Z"
python -c "import inspirecli; print(inspirecli.__version__)"   # ต้องตรงกับ tag ที่จะสร้าง (CI ตรวจซ้ำ ถ้าไม่ตรงจะไม่ build exe)
#    และเพิ่มรายการ "- **X.Y.Z — ...**" ใน changelog ของ MANUAL.md (หัวข้อ 9) ซึ่งจะเป็นข้อความของหน้า Release
# 2. add เฉพาะไฟล์ที่แก้ ระบุชื่อทีละไฟล์ (ห้าม `git add .`)
git add inspirecli/__init__.py inspirecli/<ไฟล์ที่แก้>.py tests/<ไฟล์เทสต์>.py
git commit -m 'fix(scope): ...'      # Conventional Commits: feat / fix / docs / refactor / test / chore
git tag vX.Y.Z
git push origin main
git push origin vX.Y.Z
```

จากนั้นดูที่แท็บ Actions: run ของ tag จะ build exe แล้วสร้าง Release → ดาวน์โหลด `InspireCliGenerator-vX.Y.Z.zip` จากหน้า Releases

กติกา
- ห้าม commit `config.yaml`, `secret.key`, `app_state.json` (มีรหัสผ่าน / key / path เครื่อง)
- เลขเวอร์ชัน: fix = Z+1, feature ใหม่ = Y+1 (Z=0)
- tag ที่ push ไปแล้วไม่แก้/ไม่ลบ ถ้าพลาดให้ออกเวอร์ชันใหม่ (เช่น v1.15.3 → v1.15.4)
- ก่อนแจก exe ให้ลบ `dist\config\config.yaml` และ `secret.key` ออก

กรณีงานใหญ่ที่ทำบน branch แยก (เช่น `feat/pscli-formatters`): ทดสอบบน branch นั้นจนเสร็จ
แล้ว merge กลับ `main` ก่อน จากนั้นทำขั้นตอนข้างบนตามปกติ

```powershell
git checkout main
git merge --ff-only feat/<ชื่อ branch>   # ถ้า ff-only ไม่ผ่าน แปลว่า main มี commit ใหม่ -> หยุดแล้วถามก่อน
# ...ruff / pytest / bump / commit / tag / push ตามข้างบน
git branch -d feat/<ชื่อ branch>
git push origin --delete feat/<ชื่อ branch>
```

รันเช็กแบบเดียวกับ CI ในเครื่อง: `python -m ruff check .` และ `python -m pytest -q`

### สแกน SonarQube (ก่อนออก release ที่แก้โค้ดเยอะ)

ค่าโปรเจกต์อยู่ใน `sonar-project.properties` (project key `inspire-cli-generator`) เครื่องมือติดตั้งจาก
`requirements-dev.txt` (`pysonar`, `pytest-cov`) server อยู่ที่ `http://localhost:9000`

```powershell
cd G:\python-projects\inspire-cli-generator\python
$env:SONAR_HOST_URL = "http://localhost:9000"
$env:SONAR_TOKEN = Read-Host "Sonar token" -MaskInput     # ห้ามใส่ token ในไฟล์หรือ commit

python -m pytest -q --cov=inspirecli --cov-report=xml      # สร้าง coverage.xml ให้ Sonar อ่าน
pysonar 2>&1 | Tee-Object .scannerwork\pysonar.log
```

แล้วดูผลที่ `http://localhost:9000/dashboard?id=inspire-cli-generator` แท็บ **New Code** ต้องผ่าน quality gate
(new issues = 0, coverage ≥ 80%, duplications ≤ 3%)

ถ้าต้องส่งรายการ issue ให้คนอื่นหรือ Claude ช่วยแก้ ดึงลงไฟล์ (ไฟล์ไม่มี token):

```powershell
$h = @{ Authorization = "Bearer $env:SONAR_TOKEN" }
Invoke-RestMethod -Headers $h "$env:SONAR_HOST_URL/api/issues/search?componentKeys=inspire-cli-generator&resolved=false&ps=500" |
    ConvertTo-Json -Depth 10 | Set-Content .scannerwork\sonar_issues.json -Encoding utf8
```

กติกา
- token ใช้แบบ **Project Analysis Token** ของ `inspire-cli-generator` เท่านั้น (token ของ project อื่นจะได้
  `You're not authorized to analyze this project`)
- `coverage.xml` และ `.scannerwork/` อยู่ใน `.gitignore` แล้ว ไม่ต้อง commit
- ห้ามกด Won't fix / False positive หรือใส่ `# NOSONAR` โดยไม่เขียนเหตุผลไว้ในโค้ด
  (ตอนนี้มี 2 จุด: `ips_client._base_url` - IPS ให้ /metrics แค่ HTTP, `encryption._decrypt_legacy_cbc` - อ่านค่า `ENC:` แบบเก่าเพื่อแปลงเป็น `ENC2:`)

## 6. ข้อจำกัดของการตรวจสอบในรอบนี้ (สำคัญ — อ่านก่อนใช้งานจริง)

Sandbox ที่ใช้พอร์ตโค้ดนี้เป็น Linux แบบไม่มีจอ (headless) และไม่มี `tkinter` ติดตั้งอยู่ จึงได้:

- ตรวจ syntax ของทุกไฟล์ด้วย `python -m py_compile` ผ่านหมด
- รัน unit test ทั้งหมด (`pytest`) ผ่านหมด (8/8) — ครอบคลุม config loader + placeholder resolution +
  การ build batch command ทุก edge case ที่เทสต์เดิมของ Kotlin ครอบคลุม
- รัน CLI แบบ end-to-end กับ config จำลอง (path ปลอมทั้งหมด) แล้วตรวจว่า batch file ที่เขียนออกมา
  มีรูปแบบตรงกับที่ Kotlin เดิมสร้าง (เทียบ argument ต่อ argument) และ error handling ทำงานถูกต้อง
  เมื่อหา `InspireCLI.exe` ไม่เจอ

**แต่ยังไม่ได้เปิดหน้าต่าง GUI จริงเพื่อดูด้วยตา** เพราะ sandbox นี้รัน GUI ไม่ได้เลย — กรุณารัน
`python main.py` บนเครื่อง Windows ที่มี Python + tkinter จริงเป็นก้าวแรก แล้วส่ง error/screenshot
กลับมาถ้าเจอปัญหา จะได้ไล่แก้ไปทีละจุดตามที่ตกลงกันไว้

## 7. ขั้นต่อไปที่แนะนำ (ยังไม่ได้ทำในรอบนี้)

- ทดสอบ GUI จริงบนเครื่อง Windows ที่ติดตั้ง Quadient Inspire Designer/InspireCLI.exe จริง
- พิจารณาทำ `.exe` แบบ standalone ด้วย `pyinstaller` เพื่อแจกให้ user ที่ไม่มี Python ติดตั้งใช้งานได้เลย
- พิจารณาย้าย secret (`icm.password`, `database.password`) ออกจากไฟล์ YAML แบบ plain text เหมือนที่
  README เดิมของ Kotlin แนะนำไว้เช่นกัน
