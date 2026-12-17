#!/bin/zsh
set -u
tool_dir="${0:A:h}"
if ! command -v python3 >/dev/null 2>&1; then
  print 'Python 3 پیدا نشد. این ابزار به Python 3.9 یا جدیدتر نیاز دارد.'
  read '?برای خروج Enter را بزنید. '
  exit 1
fi
while true; do
  print '\nابزار RTL و وزیرمتن — LM Studio مک'
  print '۱) بررسی سازگاری و وضعیت نصب'
  print '۲) نصب یا نصب مجدد با پشتیبان‌گیری'
  print '۳) بازگردانی آخرین نصب'
  print '۴) نمایش پشتیبان‌ها'
  print '۰) خروج'
  read 'choice?انتخاب (0 تا 4): '
  case "$choice" in
    1|۱) python3 "$tool_dir/manager.py" check ;;
    2|۲) python3 "$tool_dir/manager.py" install ;;
    3|۳) python3 "$tool_dir/manager.py" restore ;;
    4|۴) python3 "$tool_dir/manager.py" backups ;;
    0|۰) exit 0 ;;
    *) print 'گزینهٔ نامعتبر.' ;;
  esac
done
