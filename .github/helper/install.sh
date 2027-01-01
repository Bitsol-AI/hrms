#!/bin/bash

set -e

cd ~ || exit

sudo apt update
sudo apt remove mysql-server mysql-client
sudo apt install libcups2-dev redis-server mariadb-client

pip install frappe-bench

# payments and lending have no -hotfix or -dev branches
release_branch=${BRANCH_TO_CLONE%"-hotfix"}
release_branch=${release_branch%"-dev"}

# An update to a new Frappe version spans our frappe, erpnext and hrms, and each needs the others.
# Test its branches together instead of with the old versions.
update_branch() {
    case "$GITHUB_HEAD_REF" in
        chore/update-frappe-*)
            if git ls-remote --exit-code --heads "$1" "$GITHUB_HEAD_REF" > /dev/null; then
                echo "$GITHUB_HEAD_REF"
                return
            fi
            ;;
    esac
    echo "$2"
}

git clone https://github.com/Bitsol-Technologies/frappe --branch "$(update_branch https://github.com/Bitsol-Technologies/frappe "$BRANCH_TO_CLONE")" --depth 1
bench init --skip-assets --frappe-path ~/frappe --python "$(which python)" frappe-bench

mkdir ~/frappe-bench/sites/test_site
cp -r "${GITHUB_WORKSPACE}/.github/helper/site_config.json" ~/frappe-bench/sites/test_site/

# The MariaDB 11.8 client requires SSL by default, but the CI database server does not offer it.
printf '[client]\nskip-ssl\n' > ~/.my.cnf

mariadb --host 127.0.0.1 --port 3306 -u root -proot -e "SET GLOBAL character_set_server = 'utf8mb4'"
mariadb --host 127.0.0.1 --port 3306 -u root -proot -e "SET GLOBAL collation_server = 'utf8mb4_unicode_ci'"

mariadb --host 127.0.0.1 --port 3306 -u root -proot -e "CREATE USER 'test_frappe'@'localhost' IDENTIFIED BY 'test_frappe'"
mariadb --host 127.0.0.1 --port 3306 -u root -proot -e "CREATE DATABASE test_frappe"
mariadb --host 127.0.0.1 --port 3306 -u root -proot -e "GRANT ALL PRIVILEGES ON \`test_frappe\`.* TO 'test_frappe'@'localhost'"

mariadb --host 127.0.0.1 --port 3306 -u root -proot -e "FLUSH PRIVILEGES"

install_whktml() {
    wget -O /tmp/wkhtmltox.tar.xz https://github.com/frappe/wkhtmltopdf/raw/master/wkhtmltox-0.12.3_linux-generic-amd64.tar.xz
    tar -xf /tmp/wkhtmltox.tar.xz -C /tmp
    sudo mv /tmp/wkhtmltox/bin/wkhtmltopdf /usr/local/bin/wkhtmltopdf
    sudo chmod o+x /usr/local/bin/wkhtmltopdf
}
install_whktml &

cd ~/frappe-bench || exit

sed -i 's/watch:/# watch:/g' Procfile
sed -i 's/schedule:/# schedule:/g' Procfile
sed -i 's/socketio:/# socketio:/g' Procfile
sed -i 's/redis_socketio:/# redis_socketio:/g' Procfile

bench get-app payments --branch "$release_branch"
bench get-app https://github.com/Bitsol-Technologies/erpnext --branch "$(update_branch https://github.com/Bitsol-Technologies/erpnext "$BRANCH_TO_CLONE")" --resolve-deps
bench get-app https://github.com/frappe/lending --branch "$release_branch"
# hrms imports fcm_notification for push notifications
bench get-app https://github.com/Bitsol-AI/erpnext_fcm
bench get-app hrms "${GITHUB_WORKSPACE}"

bench setup requirements --dev
# Packages that hrms and fcm_notification import but do not declare. Listing frappe makes pip keep
# its version pins. dropbox 11, pinned by our frappe, needs pkg_resources, which setuptools 82 removed.
bench pip install -e ./apps/frappe "setuptools<82" firebase_admin google-apps-meet
bench start &>> ~/frappe-bench/bench_start.log &
CI=Yes bench build --app frappe &
bench --site test_site reinstall --yes

bench --verbose --site test_site install-app lending
bench --verbose --site test_site install-app fcm_notification
bench --verbose --site test_site install-app hrms