@echo off
echo [1/3] Configuring IBM MQ security identity (mq::mqAppCreds)...
docker exec fintech-ace-server bash -c "mqsisetdbparms -w /home/aceuser/ace-server -n mq::mqAppCreds -u app -p passw0rd"

echo [2/3] Deploying MQPolicyProject and PaymentGatewayMediator to ACE run/ directory...
docker exec fintech-ace-server bash -c "rm -rf /home/aceuser/ace-server/run/MQPolicyProject /home/aceuser/ace-server/run/PaymentGatewayMediator && cp -r /tmp/ace-src/MQPolicyProject /tmp/ace-src/PaymentGatewayMediator /home/aceuser/ace-server/run/"

echo [3/3] Restarting IBM ACE Integration Server (PAYMENT_GATEWAY_IS)...
docker restart fintech-ace-server
timeout /t 15 /nobreak > nul
docker logs --tail 20 fintech-ace-server