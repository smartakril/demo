#!/usr/bin/env python3
"""Запуск приложения с инициализацией БД"""
from app import app, init_db
import os

if __name__ == '__main__':
    init_db()
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)
