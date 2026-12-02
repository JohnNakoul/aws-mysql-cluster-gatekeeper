#!/bin/bash
exec > /var/log/user-data.log 2>&1
set -x

apt-get update -y
apt-get install -y mysql-server wget sysbench

systemctl start mysql
systemctl enable mysql

cat >> /etc/mysql/mysql.conf.d/mysqld.cnf <<EOF
bind-address = 0.0.0.0
server-id = 1
log_bin = /var/log/mysql/mysql-bin.log
binlog_do_db = sakila
EOF

systemctl restart mysql

mysql -e "ALTER USER 'root'@'localhost' IDENTIFIED WITH mysql_native_password BY '{{MYSQL_PASSWORD}}';"
mysql -e "CREATE USER 'root'@'%' IDENTIFIED WITH mysql_native_password BY '{{MYSQL_PASSWORD}}';"
mysql -e "GRANT ALL PRIVILEGES ON *.* TO 'root'@'%';"

mysql -u root -p{{MYSQL_PASSWORD}} -e "CREATE USER 'repl_user'@'%' IDENTIFIED WITH mysql_native_password BY '{{MYSQL_PASSWORD}}';"
mysql -u root -p{{MYSQL_PASSWORD}} -e "GRANT REPLICATION SLAVE ON *.* TO 'repl_user'@'%';"

mysql -u root -p{{MYSQL_PASSWORD}} -e "CREATE USER 'proxy_user'@'%' IDENTIFIED WITH mysql_native_password BY '{{MYSQL_PASSWORD}}';"
mysql -u root -p{{MYSQL_PASSWORD}} -e "GRANT ALL PRIVILEGES ON sakila.* TO 'proxy_user'@'%';"

mysql -u root -p{{MYSQL_PASSWORD}} -e "FLUSH PRIVILEGES;"

cd /tmp
wget https://downloads.mysql.com/docs/sakila-db.tar.gz
tar -xzf sakila-db.tar.gz
cd sakila-db
mysql -u root -p{{MYSQL_PASSWORD}} -e "SOURCE sakila-schema.sql;"
mysql -u root -p{{MYSQL_PASSWORD}} -e "SOURCE sakila-data.sql;"

echo "Manager Setup Complete" > /home/ubuntu/setup_complete.txt