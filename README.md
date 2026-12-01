# FINITY AI — V1

نظام داخلي لمكاتب المحاسبة يؤتمت الـ saisie: يقرأ الوثائق ويتحقق منها ويقترح القيود، ثم يصدّرها بعد مراجعة المحاسب.

## ما يحتويه هذا الإصدار (المراحل 1 إلى 5)

| المرحلة | المحتوى |
| --- | --- |
| 1. الأساس | FastAPI، PostgreSQL مع عزل المكاتب بـ Row-Level Security، تسجيل الدخول JWT، الأدوار الثلاثة، سجل تدقيق غير قابل للتعديل، GitHub Actions |
| 2. محرك المعالجة | الرفع (ملفات وZIP)، طابور Celery، تطبيع PDF والصور وتصحيح الميلان، PaddleOCR، طبقة LLM مستقلة (Claude أو وضع fake)، محرك أنواع الوثائق، قراءة XML El Fatoora مباشرة |
| 3. المراجعة والقيود | صفحة المراجعة (الوثيقة + الحقول + تمييز مكان كل حقل)، اقتراح القيود، تعلّم حساب كل مورد من موافقات المحاسب، التصدير CSV وExcel |
| 4. وثائق V1 | فاتورة، Avoir، شهادة الخصم من المورد، الكشف البنكي (CSV/Excel مباشرة، وPDF بـ OCR) |
| 5. الرصيد ولوحة التحكم | Ledger غير قابل للتعديل، حجز ثم خصم ثم إرجاع عند الفشل، شحن يدوي بسطر أوامر، الإحصائيات |

**غير موجود:** المرحلة 0 (التحقق من السوق، وهي ليست كوداً) ومميزات V2.

## التشغيل

المتطلب الوحيد: Docker مع Docker Compose.

```bash
cp .env.example .env
# عدّل كل كلمات السر في .env قبل التشغيل
docker compose up -d --build
docker compose exec api python -m app.cli create-office --name "Cabinet Test" --email admin@test.tn --admin-name "Mohamed" --password "MotDePasse-Solide-123" --welcome-credits 100
```

بعدها افتح `http://localhost` وسجّل الدخول بالبريد وكلمة السر اللذين اخترتهما.

**أوامر المشغّل (أنت):**

```bash
docker compose exec api python -m app.cli offices
# اشتراك (essentiel | pro | cabinet) شهري أو سنوي — الوحدات تُمنح كل شهر ولا تُرحَّل
docker compose exec api python -m app.cli subscribe --office <OFFICE_ID> --plan pro --billing annual --note "Virement 12/03"
docker compose exec api python -m app.cli renew --office <OFFICE_ID>          # تجديد بعد الدفع
docker compose exec api python -m app.cli pack --office <OFFICE_ID> --credits 500 --note "Virement 12/03"   # شحنة صالحة 12 شهراً
docker compose exec api python -m app.cli costs --days 30                     # تكلفة الذكاء الاصطناعي مقابل الوحدات
```

الأسعار والباقات في `backend/app/engine/credits.py` (`PLANS`، `PACKS`) — **أرقام مبدئية تُثبَّت بعد القياس**.
الاشتراك المنتهي: الاطلاع والتصدير فقط، ولا تُحذف المعطيات. باقة `starter` دون الجباية والأتعاب.
عرض إطلاق: `subscribe ... --discount 30 --discount-months 12`.

**الأداء (الدقة أولاً):** خدمتان للعمال — `worker` (الوثائق والذكاء الاصطناعي، `WORKER_CONCURRENCY`)
و`worker-ocr` (قراءة الصفحات الممسوحة فقط، `OCR_CONCURRENCY`). القياس على الخادم نفسه:

```bash
docker compose exec worker-ocr python -m app.cli bench --pages 20   # صفحات/دقيقة + CPU steal
docker compose exec worker python -m app.cli status                 # الوثائق المنتظرة، الزمن، التخزين
```

أي تغيير في إعدادات الـOCR (`OCR_DPI`، `OCR_ANGLE_CLS`) لا يُعتمد إلا إذا أثبت `eval` أن الدقة لم تنقص (انظر `golden/README.md`).

**تفعيل Claude:** في `.env` ضع `LLM_PROVIDER=anthropic` ومفتاح `ANTHROPIC_API_KEY`
(النماذج: `LLM_MODEL_FAST=claude-haiku-5-5`، `LLM_MODEL_MAIN=claude-sonnet-5-5`، `LLM_MODEL_STRONG=claude-opus-5-5`)، ثم:

```bash
docker compose up -d worker
```

**أوضاع الذكاء الاصطناعي** (Paramètres، بطاقة الحريف، زر Retraiter): Automatique (Haiku ثم Sonnet ثم Opus عند فشل الضوابط، ×1 وحدة)،
Précis (Sonnet، ×3)، Maximum (Opus، ×6).

في وضع `fake` (الافتراضي) تمر الوثائق بكل المراحل، لكن الحقول تبقى فارغة في الوثائق المصوّرة. أما ملفات XML وCSV وExcel فتُقرأ كاملة دون LLM.

## الاختبارات

```bash
cd backend && pip install -r requirements-dev.txt && pytest -q
cd frontend && npm install && npm test
```

اختبارات التكامل (العزل بين المكاتب، المسار الكامل من الرفع حتى التصدير، الرصيد، الصلاحيات) تحتاج PostgreSQL، وتعمل تلقائياً في GitHub Actions.

## قبل الاستعمال الحقيقي: نقاط يجب التحقق منها

1. **رموز TEIF** في `backend/app/engine/parsers/teif.py` (القاموس `CODES`): قارنها بدليل TEIF الرسمي من TTN وبملفات XML حقيقية.
2. **الحسابات الافتراضية** في `backend/app/engine/common.py` (`DEFAULT_ACCOUNTS`): راجعها مع محاسب. كل مكتب يستطيع تغييرها من صفحة الإعدادات.
3. **القيم الجبائية** (نسب TVA وFODEC والطابع ونسب الخصم من المورد) في `backend/app/init_db.py`.
4. **أسعار Claude** في `LLM_PRICES_JSON` من صفحة الأسعار الرسمية، لتظهر تكلفة كل وثيقة.
5. **حماية المعطيات:** التصريح لدى INPDP، وشروط Anthropic في الاحتفاظ بالبيانات، قبل إرسال وثائق حقيقية.

## حدود معروفة في هذا الإصدار

- الجداول تُنشأ عند التشغيل (`init_db`). أضف Alembic قبل أول تعديل على قاعدة بيانات فيها بيانات حقيقية.
- لا يوجد استرجاع لكلمة السر بالبريد. المدير يغيّرها من صفحة المستخدمين.
- الشحن يتم يدوياً بسطر الأوامر، والدفع الإلكتروني في V2.
- واجهة المستخدم بالفرنسية، لأنها لغة العمل في مكاتب المحاسبة.

## البنية

```
backend/app/
  engine/            منطق صافٍ بلا قاعدة بيانات (مختبر بالكامل)
    doctypes/        نوع وثيقة = schema + prompt + قواعد تحقق + قالب قيد
    parsers/         TEIF XML، كشوفات CSV/Excel
    analyze.py       تطبيع ← تحقق ← تحديد موضع الحقل ← ثقة ← قيود
    credits.py       قواعد الرصيد
    export.py        CSV / Excel
  llm/               طبقة المزود (anthropic / gemini / fake)
  pipeline/          Celery، التطبيع، OCR
  routers/           واجهة REST تحت /api/v1
  services/          ربط المنطق بقاعدة البيانات
frontend/src/pages/  الصفحات الإحدى عشرة
```

لإضافة نوع وثيقة جديد: ملف جديد في `engine/doctypes/` ثم تسجيله في `REGISTRY`. لا تتغير بقية النظام.
