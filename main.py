import easyocr
import cv2
import re
import time
import numpy as np

# --- НАСТРОЙКИ ---
IMAGE_PATH = '1.4.jpg' 

# Инициализируем ридер
reader = easyocr.Reader(['en'], gpu=False)

# 1. Загрузка и ОБРЕЗКА
img = cv2.imread(IMAGE_PATH)
h, w = img.shape[:2]

cropped_img = img[:, :int(w * 0.5)]

# 1. Увеличение (Upscale) в 2 раза. 
# Мелкий текст на маленьком скриншоте — главная проблема.
cropped_img = cv2.resize(cropped_img, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)

# 2. Легкое повышение резкости (Unsharp Masking)
# Создаем размытую версию
gaussian = cv2.GaussianBlur(cropped_img, (0, 0), 3.0)
# Добавляем разницу между оригиналом и размытой версией
sharpened = cv2.addWeighted(cropped_img, 1.5, gaussian, -0.5, 0)

# Опционально: сохраняем, чтобы посмотреть, что получилось
cv2.imwrite('debug_processed.png', sharpened)

# --- КОНЕЦ МЯГКОГО УЛУЧШЕНИЯ ---

# (Опционально) Сохраним для проверки
cv2.imwrite('debug_cropped.png', cropped_img) 

# 2. Распознавание
results = reader.readtext(sharpened, detail=1)

# 3. Обработка результатов
extracted_data = []
count: int = 0

for (bbox, text, prob) in results:
    clean_text = text.strip()

    if (count > 1 and count < 5):
        clean_text = clean_text.replace('o', '0').replace('O', '0')
        clean_text = re.sub(r'[^0-9$Ss]', '', clean_text)

        if re.search(r'\d', clean_text):
            clean_text = clean_text[1:]
            clean_text = clean_text[:-2] + '.' + clean_text[-2:]  

            if len(clean_text) >= 3: 
                extracted_data.append({
                    'text': clean_text
                })

    count += 1

# 4. Вывод

for i in range(0, len(extracted_data), 2):
    left_val = extracted_data[i]['text']
    
    # Проверяем, есть ли парный элемент (на случай нечетного количества)
    if i + 1 < len(extracted_data):
        right_val = extracted_data[i + 1]['text']
    else:
        right_val = "" # Если остался один элемент, выводим пустоту
        
    # Выводим с выравниванием по левому краю ({:<20})
    print(f"{left_val:<20} | {right_val:<20}")
