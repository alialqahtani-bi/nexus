# دليل تثبيت وتشغيل NEXUS

هذا الدليل يكفي لتشغيل NEXUS وإدارته على جهاز Windows بدون أي مساعدة خارجية.

## 1. ما الذي يحتاجه النظام

| المتطلب | الإصدار المختبر | لماذا | مجاني؟ |
|---|---|---|---|
| Windows 10/11 | 11 | Power BI Desktop يعمل على Windows فقط | نعم |
| Python | 3.13 (أي إصدار 3.11+) | لغة المنصة | نعم |
| PostgreSQL | 18 (أي إصدار 16+) | قاعدة البيانات | نعم |
| Git | 2.56 | حفظ النسخ ورفعها إلى GitHub | نعم |
| Node.js LTS | 26 | تشغيل خادم Power BI MCP من Microsoft | نعم |
| Power BI Desktop | 2.159 | نموذج Power BI والتحقق بـ DAX | نعم |
| مفتاح Google Gemini | الطبقة المجانية | فقط لأمر `ask` (الأسئلة باللغة الطبيعية) | نعم |

**الخدمات الخارجية:** خدمة واحدة فقط هي Google Gemini، ويحتاجها أمر `ask` وحده.
باقي الأوامر (`doctor`، `test`، `detect`، `report`، `backup`) تعمل بدون إنترنت وبدون أي مفتاح.
تنبيه: الطبقة المجانية من Gemini قد تستخدم البيانات المرسلة لتحسين نماذج Google، لذلك لا تُرسل بيانات حقيقية حساسة.

## 2. التثبيت على جهاز جديد

نفّذ هذه الأوامر في PowerShell:

```powershell
# 1) تثبيت الأدوات (مرة واحدة)
winget install -e --id Git.Git
winget install -e --id OpenJS.NodeJS.LTS
winget install -e --id Python.Python.3.13
winget install -e --id PostgreSQL.PostgreSQL.18
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned -Force

# 2) تنزيل المشروع
cd $HOME
git clone https://github.com/alialqahtani-bi/nexus.git NEXUS
cd NEXUS

# 3) بيئة Python والمكتبات
.\nexus.ps1 setup

# 4) قاعدة البيانات (تطلب كلمة مرور postgres مرة واحدة وتكتب ملف .env)
.\scripts\setup_database.ps1

# 5) توليد بيانات الشركة التجريبية وتحميلها
.\.venv\Scripts\python.exe scripts\generate_company_data.py
.\.venv\Scripts\python.exe scripts\load_company_data.py

# 6) الفحص
.\nexus.ps1 doctor
.\nexus.ps1 test
```

لتفعيل أمر `ask`: أنشئ مفتاحًا مجانيًا من https://aistudio.google.com/apikey ثم أضف إلى ملف `.env` السطر:
`GEMINI_API_KEY=المفتاح`

## 3. الاستخدام اليومي

كل الأوامر تُنفَّذ من داخل مجلد NEXUS:

| الأمر | ماذا يفعل | يحتاج |
|---|---|---|
| `.\nexus.ps1 doctor` | يفحص كل المتطلبات (قراءة فقط، لا يطبع أي كلمة سر) | - |
| `.\nexus.ps1 test` | يشغّل الاختبارات الآلية | - |
| `.\nexus.ps1 detect` | يشغّل المحللين السبعة ويقيس دقتهم مقابل المشكلات المزروعة | قاعدة البيانات |
| `.\nexus.ps1 report` | يبني التقرير التنفيذي العربي ويفتحه (`reports\`) | قاعدة البيانات |
| `.\nexus.ps1 ask "سؤالك"` | يجيب عن سؤال عمل بالعربي أو الإنجليزي ويتحقق من كل رقم | قاعدة البيانات + Gemini |
| `.\nexus.ps1 web` | يفتح واجهة الويب على `http://127.0.0.1:8765` (هذا الجهاز فقط). للإيقاف: Ctrl+C | قاعدة البيانات (+ Gemini لأسئلة الأرقام) |
| `.\nexus.ps1 reconcile` | يطابق 18 مؤشرًا بين SQL و DAX | Power BI Desktop مفتوح ومحدّث |
| `.\nexus.ps1 pbi-login` | ينسخ كلمة مرور حساب القراءة للصقها في نافذة Power BI (لا يعرضها) | - |
| `.\nexus.ps1 live` | يتحقق من Gemini ومن تطابق المؤشرات بين SQL و DAX | Power BI Desktop مفتوح |
| `.\nexus.ps1 backup` | نسخة احتياطية للملفات وقاعدة البيانات في `..\NEXUS-backups` | كلمة مرور postgres |
| `.\nexus.ps1 restore-check` | يثبت أن آخر نسخة احتياطية قابلة للاستعادة، بدون تغيير أي شيء | - |

السجلات: كل سؤال يُحفظ في `logs\agent_runs.jsonl`، وكل تشغيل للمحللين في `logs\findings_*.json`.

## 4. النسخ الاحتياطي والاستعادة

أخذ نسخة: `.\nexus.ps1 backup`، ثم التحقق منها: `.\nexus.ps1 restore-check`.

**استعادة قاعدة البيانات** (يستبدل البيانات الحالية بالنسخة، فاستخدمه فقط عند الحاجة):

```powershell
$bk = (Get-ChildItem "$HOME\NEXUS-backups" -Directory | Sort-Object Name | Select-Object -Last 1).FullName
& "C:\Program Files\PostgreSQL\18\bin\pg_restore.exe" -U postgres -h localhost -d nexus --clean --if-exists "$bk\nexus_db.dump"
```

**استعادة الملفات:** فك الأرشيف في مجلد جديد ثم انسخ ما تحتاجه:

```powershell
tar.exe -xzf "$bk\NEXUS_files.tar.gz" -C "$HOME\NEXUS-restored"
```

## 5. حل المشكلات الشائعة

| المشكلة | الحل |
|---|---|
| `running scripts is disabled` | `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned -Force` |
| `Database connection FAIL` في doctor | تأكد أن خدمة PostgreSQL تعمل: `Get-Service postgresql*` |
| `503 UNAVAILABLE` في ask | نماذج Gemini مشغولة. النظام يعيد المحاولة وينتقل لنماذج احتياطية تلقائيًا. أعد المحاولة بعد دقائق |
| `404 NOT_FOUND` لنموذج | اسم النموذج تغيّر. عدّل `NEXUS_LLM_MODEL` في `.env` |
| ملفات `data\company` غير موجودة | `.\.venv\Scripts\python.exe scripts\generate_company_data.py` |
| لا تفتح ملفات `.md` في Notepad | Notepad الجديد يضيف رموزًا لملفات Markdown. استخدم VS Code |
