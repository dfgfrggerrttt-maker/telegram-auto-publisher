# Telegram Auto-Publisher (GitHub Actions + Instinct)

نظام نشر تلقائي بالكامل ومجاني 100% لقناة Telegram، مصمم ليعمل مباشرة عبر مساعد الذكاء الاصطناعي (**Instinct**) باستخدام **GitHub Actions** و **Telegram Bot API** بدون أي خوادم أو استضافة خارجية.

## كيف يعمل النظام؟

1. يرفع **Instinct** ملف المنشور (`.md` أو `.txt`) داخل مجلد `queue/`.
2. يعمل Workflow الـ GitHub Actions (`.github/workflows/publish.yml`) تلقائياً خلال ثوانٍ.
3. ينشر السكربت (`scripts/publisher.py`) المنشور إلى قناة Telegram باستخدام الأسرار المخزنة في GitHub Secrets.
4. ينقل السكربت الملف المنشور تلقائياً إلى `published/YYYY-MM/` ويسجل تفاصيل النشر (`message_id` والوقت) في `logs/publish_log.jsonl`.
5. في حال وجود خطأ في ملف معيّن، يُنقل إلى `failed/` مع ملف `.error.txt` يشرح السبب الدقيق.

## هيكل المستودع

- `.github/workflows/publish.yml` — أتمتة النشر التلقائي عند أي رفع داخل `queue/`.
- `scripts/publisher.py` — محرك النشر (بايثون خالص بدون أي مكتبات خارجية).
- `scripts/formatter.py` — تحويل Markdown إلى Telegram HTML الآمن مع تقسيم تلقائي للمنشورات الطويلة.
- `scripts/validate_post.py` — أداة فحص اختيارية للتحقق من المنشور قبل النشر.
- `queue/` — المجلد الذي يرفع إليه Instinct المنشورات الجاهزة للنشر.
- `queue/media/` — (اختياري) لرفع الصور المرفقة بالمنشورات.
- `published/` — أرشيف المنشورات التي نُشرت بنجاح.
- `failed/` — أي منشورات فشل نشرها مع تقرير الخطأ.
- `logs/publish_log.jsonl` — سجل JSONL لكل عملية نشر ليقرأه Instinct.
- `OWNER_SETUP_AR.md` — دليل الإعداد لمرة واحدة لمالك القناة.
- `INSTINCT_INSTRUCTIONS.md` — دليل التشغيل اليومي لمساعد الذكاء الاصطناعي Instinct.
