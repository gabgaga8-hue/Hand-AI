# 🖐 Hand AI Control System

Управление ПК жестами рук через веб-камеру.

## Установка
pip install -r requirements.txt

## Запуск
python main.py

## Структура
- config.py — жесты, комбинации, настройки
- utils.py — конфиг, автозапуск, камера
- hand_tracker.py — MediaPipe
- gesture_engine.py — логика распознавания
- gui.py — интерфейс

## Сборка .exe
pyinstaller --onefile --noconsole --name HandAI --icon=icon.ico main.py