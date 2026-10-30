#!/bin/zsh
# Цепочка починок пунктов до неподвижной точки (добивка 31.10).
#
#   claude/finish_olymp_20261031/tools/chain.sh <метка> [настройки]
#
# Д1 dedupe_problem_parts → Д6 split_statement_parts → Д3 strip_part_points →
# Д4 extract_marked_answers → Д7 extract_inline_marks → Д8 review_flagged_items
# --rule stale (когда они есть), с
# --apply --no-snapshot (снимок этапа делается заранее, см. журнал, решение 1).
# Круг повторяется, пока отпечаток данных (tools/digest.py) за круг не
# перестанет меняться: последний круг и есть повторный прогон = 0. Выводы — в
# logs/chain_<метка>_<круг>_<команда>.log, отчёты — в reports/.
set -u
cd "${0:A:h}/../../.."
SETTINGS=${2:-config.settings_olympiads_screens}
TAG=$1
DIR=claude/finish_olymp_20261031
PY=./venv313/bin/python
CMDS=(dedupe_problem_parts split_statement_parts strip_part_points extract_marked_answers)
if $PY manage.py help extract_inline_marks --settings=$SETTINGS >/dev/null 2>&1; then
  CMDS+=(extract_inline_marks)
fi
# Д8: снять причины, которые после круга больше не верны.
if $PY manage.py help review_flagged_items --settings=$SETTINGS >/dev/null 2>&1; then
  CMDS+=("review_flagged_items --rule stale")
fi

DB=$($PY -c "import importlib,sys; sys.path.insert(0,'.'); import os; os.environ['DJANGO_SETTINGS_MODULE']='$SETTINGS'; import django; django.setup(); from django.conf import settings; print(settings.DATABASES['default']['NAME'])" 2>/dev/null)
digest() { $PY $DIR/tools/digest.py $DB; }
for round in 1 2 3 4 5 6 7 8; do
  start=$(digest)
  for c in $CMDS; do
    log=$DIR/logs/chain_${TAG}_${round}_${c%% *}.log
    $PY manage.py ${=c} --apply --no-snapshot --report-dir $DIR/reports --settings=$SETTINGS > $log 2>&1 || { echo "ОШИБКА: $c, см. $log"; exit 1; }
    echo "круг $round · $c: $(grep -E 'укорочено|удалено|убрано|с новой пометкой|снята|записан|заполнено|стали «чисто»' $log | tr '\n' ' ')"
  done
  if [[ $(digest) == $start ]]; then
    echo "неподвижная точка: круг $round — 0 изменений"
    exit 0
  fi
done
echo "ОШИБКА: за 8 кругов неподвижной точки нет"
exit 1
