import asyncio
import logging
from datetime import datetime, time, timedelta
import pytz
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
import sqlite3
import os
import pandas as pd
import re
import glob

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Конфигурация - ВНИМАНИЕ: замените на свои данные!
BOT_TOKEN = "8402258376:AAGCb6oec_KO4WZrgzAhBHcoAJIsHGFPI4o"  # Замените на свой токен!
ADMIN_ID = "625683314"    # Замените на свой ID!
MODERATOR_ID = "6965304519"  # Замените на ID начальника курса!

TIMEZONE = pytz.timezone('Europe/Moscow')

# Константы
EXCEL_PATTERNS = [
    "База данных курсантов*.xlsx",
    "курсанты*.xlsx",
    "база*.xlsx",
    "*.xlsx"
]

# В начале кода после создания бота
bot = Bot(token=BOT_TOKEN, timeout=30)  # Увеличиваем таймаут до 30 секунд
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

# Планировщик
scheduler = AsyncIOScheduler(timezone=TIMEZONE)

# Состояния для обычных пользователей
class UserStates(StatesGroup):
    waiting_for_phone = State()

# Клавиатура для пользователей
def get_user_keyboard():
    keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="✅ Отметиться")]
        ],
        resize_keyboard=True,
        one_time_keyboard=False
    )
    return keyboard

# Клавиатура для админа - обновленная
def get_admin_keyboard():
    keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📊 Статистика")],
            [KeyboardButton(text="👥 Пользователи")],
            [KeyboardButton(text="⭐ Специальные")],  # Новая кнопка
            [KeyboardButton(text="🔄 Обновить список")]
        ],
        resize_keyboard=True,
        one_time_keyboard=False
    )
    return keyboard

# Клавиатура для админа в режиме управления специальными пользователями
def get_admin_special_keyboard():
    keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="➕ Добавить специального")],
            [KeyboardButton(text="📋 Список специальных")],
            [KeyboardButton(text="🗑️ Удалить специального")],
            [KeyboardButton(text="◀️ Назад")]
        ],
        resize_keyboard=True,
        one_time_keyboard=False
    )
    return keyboard

# Клавиатура для модератора (Начальник курса)
def get_moderator_keyboard():
    keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📊 Статистика")],
            [KeyboardButton(text="👥 Пользователи")]
        ],
        resize_keyboard=True,
        one_time_keyboard=False
    )
    return keyboard

def add_special_users_to_database():
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    try:
        today = datetime.now(TIMEZONE).date()
        
        # Сначала удаляем ВСЕХ модераторов кроме одного
        cursor.execute("""
            DELETE FROM users 
            WHERE is_moderator = 1 
            AND telegram_id != ?
        """, (int(MODERATOR_ID),))
        
        deleted_moderators = cursor.rowcount
        if deleted_moderators > 0:
            logger.info(f"Удалено дубликатов модераторов: {deleted_moderators}")
        
        # 1. Администратор (Ермаков В.Е.)
        cursor.execute("SELECT * FROM users WHERE telegram_id = ?", (int(ADMIN_ID),))
        admin = cursor.fetchone()
        
        if not admin:
            cursor.execute('''
                INSERT INTO users 
                (telegram_id, telegram_username, full_name, phone, morning_check, evening_check, 
                 last_morning_date, last_evening_date, authorized, imported, is_admin, is_moderator, is_special)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 1, 1, 0, 0)
            ''', (
                int(ADMIN_ID),
                "lar1kkk",
                "Ермаков В.Е.",
                "+79827716242",
                1, 1, today, today,
            ))
            logger.info("Администратор (Ермаков В.Е.) добавлен в базу данных")
        else:
            cursor.execute('''
                UPDATE users 
                SET telegram_username = ?,
                    full_name = ?,
                    phone = ?,
                    authorized = 1,
                    imported = 1,
                    is_admin = 1,
                    is_moderator = 0,
                    is_special = 0,
                    morning_check = 1,
                    evening_check = 1,
                    last_morning_date = ?,
                    last_evening_date = ?
                WHERE telegram_id = ?
            ''', (
                "lar1kkk",
                "Ермаков В.Е.",
                "+79827716242",
                today, today,
                int(ADMIN_ID)
            ))
            logger.info("Администратор (Ермаков В.Е.) обновлен в базе данных")
        
        # 2. Модератор (Начальник курса) - ТОЛЬКО ОДИН
        cursor.execute("SELECT * FROM users WHERE telegram_id = ?", (int(MODERATOR_ID),))
        moderator = cursor.fetchone()
        
        if not moderator:
            cursor.execute('''
                INSERT INTO users 
                (telegram_id, telegram_username, full_name, phone, morning_check, evening_check, 
                 last_morning_date, last_evening_date, authorized, imported, is_admin, is_moderator, is_special)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 0, 0, 1, 0)
            ''', (
                int(MODERATOR_ID),
                "moderator",
                "Начальник курса",
                "+79315805539",
                0, 0, None, None,
            ))
            logger.info("Модератор добавлен в базу данных")
        else:
            # Обновляем существующего модератора
            cursor.execute('''
                UPDATE users 
                SET telegram_username = ?,
                    full_name = ?,
                    phone = ?,
                    authorized = 1,
                    morning_check = 0,
                    evening_check = 0,
                    last_morning_date = NULL,
                    last_evening_date = NULL,
                    is_admin = 0,
                    is_moderator = 1,
                    is_special = 0,
                    imported = 0
                WHERE telegram_id = ?
            ''', (
                "moderator",
                "Начальник курса",
                "+79315805539",
                int(MODERATOR_ID)
            ))
            logger.info("Модератор обновлен в базе данных")
        
        conn.commit()
        logger.info("Специальные пользователи обновлены")
        
    except Exception as e:
        logger.error(f"Ошибка добавления специальных пользователей: {e}")
        conn.rollback()
    finally:
        conn.close()

# Инициализация базы данных
def init_db():
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    # Создаем таблицу если ее нет
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id INTEGER,
        telegram_username TEXT,
        phone TEXT,
        full_name TEXT,
        morning_check BOOLEAN DEFAULT 0,
        evening_check BOOLEAN DEFAULT 0,
        last_morning_date DATE,
        last_evening_date DATE,
        registered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        imported BOOLEAN DEFAULT 0,
        authorized BOOLEAN DEFAULT 0,
        is_admin BOOLEAN DEFAULT 0,
        is_moderator BOOLEAN DEFAULT 0,
        is_special BOOLEAN DEFAULT 0
    )
    ''')
    
    # Проверяем существование столбцов и добавляем если их нет
    cursor.execute("PRAGMA table_info(users)")
    columns = {column[1]: True for column in cursor.fetchall()}
    
    if 'authorized' not in columns:
        logger.info("Добавляю столбец 'authorized' в таблицу users...")
        cursor.execute("ALTER TABLE users ADD COLUMN authorized BOOLEAN DEFAULT 0")
    
    if 'is_admin' not in columns:
        logger.info("Добавляю столбец 'is_admin' в таблицу users...")
        cursor.execute("ALTER TABLE users ADD COLUMN is_admin BOOLEAN DEFAULT 0")
    
    if 'is_moderator' not in columns:
        logger.info("Добавляю столбец 'is_moderator' в таблицу users...")
        cursor.execute("ALTER TABLE users ADD COLUMN is_moderator BOOLEAN DEFAULT 0")
    
    if 'is_special' not in columns:
        logger.info("Добавляю столбец 'is_special' в таблицу users...")
        cursor.execute("ALTER TABLE users ADD COLUMN is_special BOOLEAN DEFAULT 0")
    
    conn.commit()
    conn.close()
    logger.info("База данных инициализирована")
    
    # Добавляем специальных пользователей в базу
    add_special_users_to_database()

# Функция для проверки пользователя в базе
async def check_user_in_database(phone=None, username=None):
    """Проверяет, есть ли пользователь в базе данных по номеру телефона или username"""
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    user_data = None
    
    # Сначала ищем по телефону
    if phone:
        # Форматируем телефон для поиска
        search_phone = re.sub(r'\D', '', phone)
        if search_phone.startswith('8'):
            search_phone = '7' + search_phone[1:]
        elif search_phone.startswith('+7'):
            search_phone = '7' + search_phone[2:]
        
        # Ищем совпадения (полное или частичное)
        cursor.execute("""
            SELECT id, full_name, telegram_username, phone, telegram_id, authorized, is_special
            FROM users 
            WHERE (phone LIKE ? OR phone LIKE ? OR phone LIKE ?) 
            AND is_admin = 0 AND is_moderator = 0
        """, (
            f"%{search_phone}%",
            f"%{search_phone[-10:]}%",  # Последние 10 цифр
            f"%{search_phone[-9:]}%"    # Последние 9 цифр (без кода страны)
        ))
        result = cursor.fetchone()
        
        if result:
            user_data = {
                'id': result[0],
                'full_name': result[1],
                'telegram_username': result[2],
                'phone': result[3],
                'telegram_id': result[4],
                'authorized': bool(result[5]),
                'is_special': bool(result[6])
            }
    
    # Если не нашли по телефону, ищем по username
    if not user_data and username:
        clean_username = str(username).replace('@', '').strip()
        
        cursor.execute("""
            SELECT id, full_name, telegram_username, phone, telegram_id, authorized, is_special
            FROM users 
            WHERE (telegram_username LIKE ? OR telegram_username LIKE ?) 
            AND is_admin = 0 AND is_moderator = 0
        """, (
            f"%{clean_username}%",
            f"%{username}%"
        ))
        result = cursor.fetchone()
        
        if result:
            user_data = {
                'id': result[0],
                'full_name': result[1],
                'telegram_username': result[2],
                'phone': result[3],
                'telegram_id': result[4],
                'authorized': bool(result[5]),
                'is_special': bool(result[6])
            }
    
    conn.close()
    return user_data

# Функция импорта данных из локального Excel файла (адаптирована под вашу структуру)
async def import_from_local_excel():
    excel_file = find_excel_file()
    
    if not excel_file:
        return {
            'success': False,
            'error': 'Excel файл не найден в папке бота.\n\nПоместите файл в папку с ботом.'
        }
    
    try:
        logger.info(f"Найден файл для импорта: {excel_file}")
        
        # Читаем Excel файл с вашей структурой
        try:
            # Ваш файл имеет заголовки в первой строке
            df = pd.read_excel(excel_file, sheet_name=0, header=0)
            logger.info(f"Успешно прочитан файл: {df.shape[0]} строк, {df.shape[1]} колонок")
            
            # Проверяем структуру файла
            if df.shape[1] < 3:
                return {
                    'success': False,
                    'error': f'В файле недостаточно колонок: {df.shape[1]} (нужно минимум 3)'
                }
            
            # Определяем колонки по заголовкам
            column_mapping = {}
            for col_name in df.columns:
                col_str = str(col_name).lower().strip()
                
                if any(keyword in col_str for keyword in ['фамил', 'фио', 'имя', 'fio', 'name', 'фамилия и инициалы']):
                    column_mapping['full_name'] = col_name
                elif any(keyword in col_str for keyword in ['id', 'telegram', 'username', 'юзер', 'ник', '@']):
                    column_mapping['telegram_username'] = col_name
                elif any(keyword in col_str for keyword in ['телефон', 'phone', 'номер', 'тел', 'телеф', 'номер телефона']):
                    column_mapping['phone'] = col_name
            
            logger.info(f"Найдены колонки: {column_mapping}")
            
            # Проверяем, что нашли все необходимые колонки
            if 'full_name' not in column_mapping:
                # Пробуем определить колонку по содержимому
                for col_name in df.columns:
                    first_val = str(df[col_name].iloc[0]) if len(df) > 0 else ""
                    if 'алисултанов' in first_val.lower():
                        column_mapping['full_name'] = col_name
                        logger.info(f"Найдена колонка ФИО по содержимому: {col_name}")
                        break
            
            if 'full_name' not in column_mapping:
                return {
                    'success': False,
                    'error': 'Не найдена колонка с ФИО в файле.'
                }
            
        except Exception as e:
            logger.error(f"Ошибка чтения файла: {e}")
            return {
                'success': False,
                'error': f'Ошибка чтения файла: {str(e)}'
            }
        
        conn = sqlite3.connect('attendance.db')
        cursor = conn.cursor()
        
        imported_count = 0
        updated_count = 0
        errors = []
        
        for idx, row in df.iterrows():
            try:
                # Пропускаем пустые строки
                if row.isna().all():
                    continue
                
                # Получаем данные из строки
                full_name = None
                telegram_username = None
                phone = None
                
                # ФИО
                if 'full_name' in column_mapping and column_mapping['full_name'] in row:
                    full_name = str(row[column_mapping['full_name']]).strip()
                    # Убираем лишние пробелы в ФИО
                    full_name = ' '.join(full_name.split())
                
                if not full_name or full_name.lower() in ['nan', 'none', '']:
                    continue
                
                # Telegram username
                if 'telegram_username' in column_mapping and column_mapping['telegram_username'] in row:
                    raw_username = row[column_mapping['telegram_username']]
                    if pd.notna(raw_username):
                        telegram_username = str(raw_username).strip()
                        if telegram_username.lower() in ['nan', 'none', '']:
                            telegram_username = None
                        # Убираем @ в начале если есть
                        if telegram_username and telegram_username.startswith('@'):
                            telegram_username = telegram_username[1:]
                
                # Phone
                if 'phone' in column_mapping and column_mapping['phone'] in row:
                    raw_phone = row[column_mapping['phone']]
                    if pd.notna(raw_phone):
                        phone = str(raw_phone).strip()
                        if phone.lower() in ['nan', 'none', '']:
                            phone = None
                
                # Форматируем телефон
                if phone and phone.lower() not in ['nan', 'none', '']:
                    # Убираем все нецифровые символы
                    phone = re.sub(r'\D', '', phone)
                    if phone.startswith('8'):
                        phone = '7' + phone[1:]
                    elif phone.startswith('+7'):
                        phone = '7' + phone[2:]
                    elif not phone.startswith('7'):
                        phone = '7' + phone
                else:
                    phone = None
                
                # Проверяем существование записи
                existing_id = None
                
                # Сначала ищем по имени (точное совпадение)
                if full_name:
                    cursor.execute("SELECT id FROM users WHERE full_name = ?", (full_name,))
                    result = cursor.fetchone()
                    if result:
                        existing_id = result[0]
                
                # Если не нашли по имени, ищем по телефону
                if not existing_id and phone:
                    cursor.execute("SELECT id FROM users WHERE phone = ?", (phone,))
                    result = cursor.fetchone()
                    if result:
                        existing_id = result[0]
                
                # Если не нашли по телефону, ищем по username
                if not existing_id and telegram_username:
                    cursor.execute("SELECT id FROM users WHERE telegram_username = ?", (telegram_username,))
                    result = cursor.fetchone()
                    if result:
                        existing_id = result[0]
                
                if existing_id:
                    # Обновляем существующую запись
                    cursor.execute('''
                        UPDATE users 
                        SET telegram_username = ?, phone = ?, imported = 1
                        WHERE id = ?
                    ''', (telegram_username, phone, existing_id))
                    updated_count += 1
                    logger.debug(f"Обновлен: {full_name}")
                else:
                    # Добавляем новую запись
                    cursor.execute('''
                        INSERT INTO users 
                        (full_name, telegram_username, phone, imported, authorized)
                        VALUES (?, ?, ?, 1, 0)
                    ''', (full_name, telegram_username, phone))
                    imported_count += 1
                    logger.debug(f"Добавлен: {full_name}")
                    
            except Exception as e:
                errors.append(f"Строка {idx+2}: {str(e)[:100]}")
                logger.error(f"Ошибка в строке {idx+2}: {e}")
        
        conn.commit()
        
        # Статистика после импорта
        cursor.execute("SELECT COUNT(*) FROM users WHERE imported = 1")
        total_imported = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM users")
        total_in_db = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM users WHERE full_name IS NOT NULL AND full_name != ''")
        with_names = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM users WHERE authorized = 1 AND is_admin = 0 AND is_moderator = 0")
        authorized_count = cursor.fetchone()[0]
        
        conn.close()
        
        result = {
            'success': True,
            'imported': imported_count,
            'updated': updated_count,
            'total_processed': imported_count + updated_count,
            'total_in_db': total_in_db,
            'total_imported': total_imported,
            'with_names': with_names,
            'authorized': authorized_count,
            'filename': excel_file,
            'errors': errors[:10] if errors else []
        }
        
        logger.info(f"Импорт завершен: {imported_count} новых, {updated_count} обновлено")
        logger.info(f"Всего в базе: {total_in_db} записей, из Excel: {total_imported}, с именами: {with_names}")
        
        return result
        
    except Exception as e:
        logger.error(f"Ошибка импорта из {excel_file}: {e}", exc_info=True)
        return {
            'success': False,
            'error': f'Ошибка чтения файла: {str(e)}',
            'filename': excel_file
        }

# Поиск Excel файла в директории
def find_excel_file():
    for pattern in EXCEL_PATTERNS:
        files = glob.glob(pattern)
        if files:
            files.sort(key=os.path.getmtime, reverse=True)
            return files[0]
    return None

async def cleanup_ermakov_duplicates():
    """Удаляет дубликаты Ермакова В.Е. из базы данных"""
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    try:
        # Находим все записи Ермакова В.Е.
        cursor.execute("""
            SELECT id, telegram_id, telegram_username, phone, is_admin, authorized, imported 
            FROM users 
            WHERE full_name LIKE '%Ермаков%' OR full_name LIKE '%Ermakov%'
        """)
        
        all_ermakovs = cursor.fetchall()
        logger.info(f"Найдено записей Ермакова: {len(all_ermakovs)}")
        
        if len(all_ermakovs) <= 1:
            logger.info("Дубликатов Ермакова не найдено")
            return True
        
        # Ищем правильную запись (с telegram_id = ADMIN_ID)
        correct_entry = None
        other_entries = []
        
        for entry in all_ermakovs:
            entry_id, telegram_id, username, phone, is_admin, authorized, imported = entry
            if telegram_id == int(ADMIN_ID):
                correct_entry = entry
            else:
                other_entries.append(entry)
        
        if not correct_entry:
            # Если нет записи с правильным telegram_id, создаем ее
            cursor.execute('''
                INSERT INTO users 
                (telegram_id, telegram_username, full_name, phone, 
                 morning_check, evening_check, last_morning_date, last_evening_date,
                 authorized, imported, is_admin, is_moderator, is_special)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 1, 1, 0, 0)
            ''', (
                int(ADMIN_ID),
                "lar1kkk",
                "Ермаков В.Е.",
                "+79827716242",
                1, 1, datetime.now(TIMEZONE).date(), datetime.now(TIMEZONE).date(),
            ))
            logger.info("Создана правильная запись Ермакова В.Е.")
            correct_entry_id = cursor.lastrowid
        else:
            correct_entry_id = correct_entry[0]
            # Обновляем правильную запись
            cursor.execute('''
                UPDATE users 
                SET telegram_username = 'lar1kkk',
                    full_name = 'Ермаков В.Е.',
                    phone = '+79827716242',
                    authorized = 1,
                    imported = 1,
                    is_admin = 1,
                    is_moderator = 0,
                    is_special = 0,
                    morning_check = 1,
                    evening_check = 1,
                    last_morning_date = ?,
                    last_evening_date = ?
                WHERE id = ?
            ''', (datetime.now(TIMEZONE).date(), datetime.now(TIMEZONE).date(), correct_entry_id))
            logger.info(f"Обновлена правильная запись Ермакова (ID: {correct_entry_id})")
        
        # Удаляем все остальные записи Ермакова
        if other_entries:
            other_ids = [str(entry[0]) for entry in other_entries]
            placeholders = ','.join('?' * len(other_ids))
            
            cursor.execute(f"""
                DELETE FROM users 
                WHERE id IN ({placeholders}) 
                AND id != ?
            """, (*other_ids, correct_entry_id))
            
            deleted_count = cursor.rowcount
            logger.info(f"Удалено {deleted_count} дубликатов Ермакова В.Е.")
        
        # Также удаляем все записи без ФИО или с пустым именем
        cursor.execute("DELETE FROM users WHERE full_name IS NULL OR full_name = ''")
        if cursor.rowcount > 0:
            logger.info(f"Удалено {cursor.rowcount} записей без имени")
        
        conn.commit()
        return True
        
    except Exception as e:
        logger.error(f"Ошибка очистки дубликатов Ермакова: {e}")
        conn.rollback()
        return False
    finally:
        conn.close()

# Команда /start - исправленная часть для обычных пользователей
@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    user_id = str(message.from_user.id)
    
    # Проверяем, является ли пользователь админом
    if user_id == ADMIN_ID:
        add_special_users_to_database()
        
        await message.answer(
            "👑 Вы вошли как администратор!\n"
            "• Вы всегда отмечены утром и вечером (автоматически)\n"
            "• Вы получаете все отчеты\n"
            "• Вы можете управлять специальными пользователями (отмечаются автоматически)\n\n"
            "Используйте кнопки ниже для управления:",
            reply_markup=get_admin_keyboard()
        )
        return
    
    # Проверяем, является ли пользователь модератором
    if user_id == MODERATOR_ID:
        add_special_users_to_database()
        
        await message.answer(
            "👔 Вы вошли как Начальник курса!\n"
            "• Вы НЕ отмечаетесь, а только наблюдаете\n"
            "• Вы получаете все отчеты об отметках\n"
            "• Вы можете просматривать статистику\n"
            "• Вы можете просматривать список курсантов\n\n"
            "Используйте кнопки ниже:",
            reply_markup=get_moderator_keyboard()
        )
        return
    
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    # Проверяем, авторизован ли пользователь
    cursor.execute("SELECT * FROM users WHERE telegram_id = ? AND authorized = 1 AND is_admin = 0 AND is_moderator = 0", (int(user_id),))
    user = cursor.fetchone()
    
    if user:
        # Пользователь уже авторизован - показываем ТОЛЬКО кнопку "✅ Отметиться"
        keyboard = ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="✅ Отметиться")]
            ],
            resize_keyboard=True,
            one_time_keyboard=False
        )
        
        await message.answer(
            f"Добро пожаловать, {user[4]}! Вы уже авторизованы.\n"
            "Используйте кнопку ниже для отметки.\n"
            "✅ - отметиться утром (07:00-07:40) или вечером (18:00-20:40)",
            reply_markup=keyboard
        )
        conn.close()
        return
    
    # Проверяем по username
    username = message.from_user.username
    if username:
        # Ищем пользователя по username в базе
        user_data = await check_user_in_database(username=username)
        if user_data:
            if user_data['authorized']:
                # Пользователь найден и уже авторизован другим аккаунтом
                await message.answer(
                    f"❌ Пользователь @{username} уже авторизован другим аккаунтом Telegram.\n"
                    "Обратитесь к администратору."
                )
                conn.close()
                return
            else:
                # Пользователь найден в базе, но еще не авторизован
                cursor.execute(
                    "UPDATE users SET telegram_id = ?, authorized = 1 WHERE id = ?",
                    (int(user_id), user_data['id'])
                )
                conn.commit()
                
                # После авторизации показываем ТОЛЬКО кнопку "✅ Отметиться"
                keyboard = ReplyKeyboardMarkup(
                    keyboard=[
                        [KeyboardButton(text="✅ Отметиться")]
                    ],
                    resize_keyboard=True,
                    one_time_keyboard=False
                )
                
                await message.answer(
                    f"✅ Успешная авторизация!\n"
                    f"Добро пожаловать, {user_data['full_name']}!\n\n"
                    "Теперь вы можете отмечаться:\n"
                    "• Утро: 07:00 - 07:40\n"
                    "• Вечер: 18:00 - 20:40",
                    reply_markup=keyboard
                )
                
                # Уведомляем админа
                await bot.send_message(
                    ADMIN_ID,
                    f"✅ Новый пользователь авторизовался:\n"
                    f"👤 {user_data['full_name']}\n"
                    f"📱 {user_data['phone'] or 'нет телефона'}\n"
                    f"👤 @{username}\n"
                    f"🆔 {user_id}"
                )
                
                # Уведомляем модератора
                await bot.send_message(
                    MODERATOR_ID,
                    f"✅ Новый пользователь авторизовался:\n"
                    f"👤 {user_data['full_name']}\n"
                    f"📱 {user_data['phone'] or 'нет телефона'}\n"
                    f"👤 @{username}"
                )
                conn.close()
                return
    
    # Если не нашли по username, просим номер телефона
    await message.answer(
        "Для использования бота необходимо пройти авторизацию.\n\n"
        "Пожалуйста, поделитесь номером телефона для проверки в базе данных.",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="📱 Поделиться номером", request_contact=True)]
            ],
            resize_keyboard=True,
            one_time_keyboard=True
        )
    )
    await state.set_state(UserStates.waiting_for_phone)
    
    conn.close()

# Обработка контакта - исправленная часть
@dp.message(UserStates.waiting_for_phone, F.contact)
async def process_contact(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    username = message.from_user.username
    phone = message.contact.phone_number
    
    # Проверяем пользователя в базе
    user_data = await check_user_in_database(phone=phone, username=username)
    
    if not user_data:
        # Пользователь не найден в базе
        await message.answer(
            "❌ Вы не найдены в базе данных.\n"
            "Если вы считаете, что это ошибка, обратитесь к администратору."
        )
        await state.clear()
        return
    
    if user_data['authorized']:
        # Пользователь уже авторизован
        if user_data['telegram_id'] == user_id:
            # Показываем ТОЛЬКО кнопку "✅ Отметиться"
            keyboard = ReplyKeyboardMarkup(
                keyboard=[
                    [KeyboardButton(text="✅ Отметиться")]
                ],
                resize_keyboard=True,
                one_time_keyboard=False
            )
            
            await message.answer(
                f"✅ Вы уже авторизованы!\n"
                f"Добро пожаловать, {user_data['full_name']}!",
                reply_markup=keyboard
            )
        else:
            await message.answer(
                f"❌ Пользователь {user_data['full_name']} уже авторизован другим аккаунтом Telegram.\n"
                "Обратитесь к администратору."
            )
        await state.clear()
        return
    
    # Пользователь найден, но еще не авторизован - авторизуем
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    cursor.execute(
        "UPDATE users SET telegram_id = ?, telegram_username = ?, authorized = 1 WHERE id = ?",
        (user_id, username, user_data['id'])
    )
    conn.commit()
    conn.close()
    
    # После авторизации показываем ТОЛЬКО кнопку "✅ Отметиться"
    keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="✅ Отметиться")]
        ],
        resize_keyboard=True,
        one_time_keyboard=False
    )
    
    await message.answer(
        f"✅ Успешная авторизация!\n"
        f"Добро пожаловать, {user_data['full_name']}!\n\n"
        "Теперь вы можете отмечаться:\n"
        "• Утро: 07:00 - 07:40\n"
        "• Вечер: 18:00 - 20:40",
        reply_markup=keyboard
    )
    
    # Уведомляем админа
    await bot.send_message(
        ADMIN_ID,
        f"✅ Новый пользователь авторизовался:\n"
        f"👤 {user_data['full_name']}\n"
        f"📱 {user_data['phone'] or 'нет телефона'}\n"
        f"👤 @{username}\n"
        f"🆔 {user_id}"
    )
    
    # Уведомляем модератора
    await bot.send_message(
        MODERATOR_ID,
        f"✅ Новый пользователь авторизовался:\n"
        f"👤 {user_data['full_name']}\n"
        f"📱 {user_data['phone'] or 'нет телефона'}\n"
        f"👤 @{username}"
    )
    
    await state.clear()

# Обработка кнопки "👥 Пользователи" - ВОССТАНОВЛЕННАЯ ЛОГИКА ДЛЯ МОДЕРАТОРА
@dp.message(F.text == "👥 Пользователи")
async def handle_users_button(message: types.Message):
    user_id = str(message.from_user.id)
    
    # Проверяем права
    if user_id != ADMIN_ID and user_id != MODERATOR_ID:
        await message.answer("⛔ Эта функция только для администратора и начальника курса")
        return
    
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    if user_id == ADMIN_ID:
        # Админ видит ВСЕХ пользователей с разными статусами
        cursor.execute("""
            SELECT full_name, telegram_username, phone, authorized, telegram_id, 
                   is_special, is_moderator, is_admin, imported
            FROM users 
            WHERE full_name IS NOT NULL AND full_name != ''
            ORDER BY 
                CASE WHEN is_admin = 1 THEN 0 ELSE 1 END,
                CASE WHEN is_moderator = 1 THEN 1 ELSE 2 END,
                CASE WHEN is_special = 1 THEN 3 ELSE 4 END,
                CASE WHEN authorized = 1 THEN 0 ELSE 1 END,
                full_name
        """)
    else:
        # Модератор видит ВСЕХ пользователей из Excel файла (imported = 1) и Ермакова В.Е.
        cursor.execute("""
        SELECT full_name, telegram_username, phone, authorized, telegram_id, 
               is_special, is_moderator, is_admin
        FROM users 
        WHERE full_name IS NOT NULL AND full_name != '' 
            AND (imported = 1 OR full_name = 'Ермаков В.Е.')  -- Ермаков В.Е. тоже показывается
            AND is_moderator = 0  -- Исключаем самого модератора
        ORDER BY 
            full_name  -- Просто по алфавиту, без приоритетов
        """)
    
    users = cursor.fetchall()
    conn.close()
    
    if not users:
        await message.answer("📭 В базе данных нет пользователей с ФИО")
        return
    
    # Создаем список
    if user_id == ADMIN_ID:
        user_list = "📋 ПОЛНЫЙ СПИСОК ПОЛЬЗОВАТЕЛЕЙ:\n\n"
    else:
        user_list = "📋 СПИСОК КУРСАНТОВ И АДМИНИСТРАТОРА:\n\n"
    
    total_count = len(users)
    authorized_count = 0
    special_count = 0
    admin_count = 0
    
    # Отправляем пользователей частями
    current_batch = ""
    
    for i, user in enumerate(users, 1):
        if user_id == ADMIN_ID:
            full_name, telegram_username, phone, authorized, telegram_id, is_special, is_moderator, is_admin, imported = user
        else:
            full_name, telegram_username, phone, authorized, telegram_id, is_special, is_moderator, is_admin = user
        
        # Считаем статистику
        if authorized:
            authorized_count += 1
        
        if is_special:
            special_count += 1
        
        if is_admin:
            admin_count += 1
        
        # Определяем статус пользователя (ДЛЯ АДМИНА И МОДЕРАТОРА ПО-РАЗНОМУ)
        if user_id == ADMIN_ID:
            # Для админа
            if is_admin:
                status = "👑"
            elif is_moderator:
                status = "👔"
            elif is_special:
                status = "⭐"  # Специальные пользователи - только звездочка
            else:
                status = "✅" if authorized else "❌"
        else:
            # Для модератора - ВСЕ пользователи показываются как обычные с галочкой
            if authorized:
                status = "✅"  # Все авторизованные (включая Ермакова) - галочка
            else:
                status = "❌"
        
        # Форматируем ФИО
        formatted_name = full_name if full_name and str(full_name).lower() != 'nan' else "❓ Нет имени"
        
        # Форматируем Telegram username
        formatted_username = "—"
        if telegram_username and str(telegram_username).lower() not in ['nan', 'none', '']:
            clean_username = str(telegram_username).strip()
            if clean_username.startswith('@'):
                formatted_username = clean_username
            else:
                formatted_username = f"@{clean_username}"
        
        # Форматируем номер телефона
        formatted_phone = "—"
        if phone and str(phone).lower() not in ['nan', 'none', '']:
            clean_phone = str(phone).strip()
            if clean_phone.startswith('@'):  # На случай если в поле телефона username
                clean_phone = clean_phone[1:]
            
            if len(clean_phone) == 11 and clean_phone.startswith('7'):
                formatted_phone = f"+7 ({clean_phone[1:4]}) {clean_phone[4:7]}-{clean_phone[7:9]}-{clean_phone[9:]}"
            elif len(clean_phone) == 10:
                formatted_phone = f"+7 ({clean_phone[0:3]}) {clean_phone[3:6]}-{clean_phone[6:8]}-{clean_phone[8:]}"
            elif len(clean_phone) >= 10:
                formatted_phone = clean_phone
        
        # Формируем запись о пользователе
        user_entry = f"{status} {i}. {formatted_name}\n"
        user_entry += f"   👤 {formatted_username}\n"
        user_entry += f"   📞 {formatted_phone}\n"
        
        if user_id == ADMIN_ID:
            if is_admin:
                user_entry += f"   👑 Администратор (всегда отмечен)\n"
            elif is_moderator:
                user_entry += f"   👔 Начальник курса (наблюдатель)\n"
            elif is_special:
                user_entry += f"   ⭐ Отмечается автоматически\n"
            
            if telegram_id:
                user_entry += f"   🆔 {telegram_id}\n"
        else:
            # Для модератора не показываем детали о спецпользователях
            if is_admin:
                user_entry += f"   👑 Администратор\n"
            
            if telegram_id:
                user_entry += f"   🆔 {telegram_id}\n"
            elif authorized:
                user_entry += f"   📱 Отметка через Telegram\n"
        
        user_entry += "\n"
        
        # Проверяем лимит сообщений
        if len(current_batch) + len(user_entry) > 4000:
            await message.answer(current_batch)
            current_batch = user_entry
        else:
            current_batch += user_entry
    
    # Добавляем статистику
    if current_batch:
        if user_id == ADMIN_ID:
            stats = f"\n📊 СТАТИСТИКА:\n"
            stats += f"• Всего пользователей: {total_count}\n"
            stats += f"• 👑 Администраторов: {admin_count}\n"
            stats += f"• 👔 Начальников курса: 1\n"
            stats += f"• ⭐ Специальных (автоотметка): {special_count}\n"
            stats += f"• ✅ Авторизовано: {authorized_count}\n"
            stats += f"• ❌ Не авторизовано: {total_count - authorized_count}\n"
        else:
            stats = f"\n📊 СТАТИСТИКА:\n"
            stats += f"• Всего пользователей: {total_count}\n"
            stats += f"• ✅ Авторизовано: {authorized_count}\n"
            stats += f"• ❌ Не авторизовано: {total_count - authorized_count}\n"
        
        current_batch += stats
        await message.answer(current_batch)

# Обработка кнопки "🔄 Обновить список" (только для админа)
@dp.message(F.text == "🔄 Обновить список")
async def handle_refresh_button(message: types.Message):
    if str(message.from_user.id) != ADMIN_ID:
        await message.answer("⛔ Эта функция только для администратора")
        return
    
    try:
        await message.answer("🔄 Обновляю список пользователей...")
        # Добавляем небольшую задержку
        await asyncio.sleep(0.5)
        await handle_users_button(message)
    except Exception as e:
        logger.error(f"Ошибка при обновлении списка: {e}")
        await message.answer(f"❌ Ошибка при обновлении списка: {str(e)[:100]}")

# Обработка кнопки "📊 Статистика"
@dp.message(F.text == "📊 Статистика")
async def handle_stats_button(message: types.Message):
    user_id = str(message.from_user.id)
    
    # Проверяем права
    if user_id != ADMIN_ID and user_id != MODERATOR_ID:
        await message.answer("⛔ Эта функция только для администратора и начальника курса")
        return
    
    await cmd_stats(message)

# Команда /stats - ВОССТАНОВЛЕННАЯ ЛОГИКА ДЛЯ МОДЕРАТОРА
@dp.message(Command("stats"))
async def cmd_stats(message: types.Message):
    user_id = str(message.from_user.id)
    
    # Проверяем права
    if user_id != ADMIN_ID and user_id != MODERATOR_ID:
        await message.answer("Эта команда только для администратора и начальника курса")
        return
    
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    if user_id == ADMIN_ID:
        # Статистика для админа
        cursor.execute("SELECT COUNT(*) FROM users")
        total = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM users WHERE authorized = 1")
        authorized = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM users WHERE imported = 1")
        imported = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM users WHERE phone IS NOT NULL AND phone != ''")
        with_phone = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM users WHERE is_special = 1")
        special = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM users WHERE is_moderator = 1")
        moderators = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM users WHERE is_admin = 1")
        admins = cursor.fetchone()[0]
        
        today = datetime.now(TIMEZONE).date()
        cursor.execute(
            "SELECT COUNT(*) FROM users WHERE morning_check = 1 AND last_morning_date = ? AND is_admin = 0 AND is_moderator = 0",
            (today,)
        )
        morning_checked = cursor.fetchone()[0]
        
        cursor.execute(
            "SELECT COUNT(*) FROM users WHERE evening_check = 1 AND last_evening_date = ? AND is_admin = 0 AND is_moderator = 0",
            (today,)
        )
        evening_checked = cursor.fetchone()[0]
        
        # Получаем информацию о специальных пользователях
        cursor.execute(
            "SELECT full_name, telegram_username, phone FROM users WHERE is_special = 1"
        )
        special_users = cursor.fetchall()
        
        # Получаем информацию о модераторах
        cursor.execute(
            "SELECT full_name, telegram_username, phone FROM users WHERE is_moderator = 1"
        )
        moderator_list = cursor.fetchall()
        
    else:
        # Статистика для модератора
        today = datetime.now(TIMEZONE).date()
    
    # Все пользователи из Excel файла + админ
    cursor.execute("""
        SELECT COUNT(*) FROM users 
        WHERE (imported = 1 OR is_admin = 1) 
        AND is_moderator = 0
    """)
    total_imported = cursor.fetchone()[0]
    
    # Авторизованные пользователи (включая админа и спецпользователей)
    cursor.execute("""
        SELECT COUNT(*) FROM users 
        WHERE authorized = 1 
        AND (imported = 1 OR is_admin = 1) 
        AND is_moderator = 0
    """)
    authorized = cursor.fetchone()[0]
    
    # Утренние отметки ВСЕХ авторизованных пользователей
    cursor.execute("""
        SELECT COUNT(*) FROM users 
        WHERE morning_check = 1 AND last_morning_date = ? 
        AND authorized = 1 AND is_moderator = 0
    """, (today,))
    morning_checked = cursor.fetchone()[0]
    
    # Вечерние отметки ВСЕХ авторизованных пользователей
    cursor.execute("""
        SELECT COUNT(*) FROM users 
        WHERE evening_check = 1 AND last_evening_date = ? 
        AND authorized = 1 AND is_moderator = 0
    """, (today,))
    evening_checked = cursor.fetchone()[0]
         
    conn.close()
    
    if user_id == ADMIN_ID:
        stats = f"📊 ПОЛНАЯ СТАТИСТИКА БАЗЫ ДАННЫХ:\n\n"
        stats += f"👥 Всего пользователей: {total}\n"
        stats += f"✅ Авторизовано: {authorized}\n"
        stats += f"📥 Импортировано из Excel: {imported}\n"
        stats += f"📞 С номером телефона: {with_phone}\n"
        stats += f"👑 Администраторов: {admins}\n"
        stats += f"👔 Начальников курса: {moderators}\n"
        stats += f"⭐ Специальных пользователей: {special}\n\n"
        
        stats += f"📅 Сегодня ({today}):\n"
        stats += f"🌅 Утренних отметок курсантов: {morning_checked}/{authorized - moderators - admins}\n"
        stats += f"🌃 Вечерних отметок курсантов: {evening_checked}/{authorized - moderators - admins}\n\n"
        
        if moderator_list:
            stats += f"👔 Начальники курса (наблюдатели):\n"
            for moderator in moderator_list:
                stats += f"• {moderator[0]}\n"
                stats += f"  👤 @{moderator[1] or 'нет username'}\n"
                stats += f"  📞 {moderator[2] or 'нет'}\n\n"
    
    else:
        # Статистика для модератора
        stats = f"📊 СТАТИСТИКА КУРСАНТОВ:\n\n"
        stats += f"👥 Всего курсантов (из Excel): {total_imported}\n"
        stats += f"✅ Авторизовано: {authorized}\n"
        stats += f"❌ Не авторизовано: {total_imported - authorized}\n\n"
        
        stats += f"📅 Сегодня ({today}):\n"
        stats += f"🌅 Утренних отметок: {morning_checked}/{authorized}\n"
        stats += f"🌃 Вечерних отметок: {evening_checked}/{authorized}\n"
            
    await message.answer(stats)

# ============================================================================
# УПРАВЛЕНИЕ СПЕЦИАЛЬНЫМИ ПОЛЬЗОВАТЕЛЯМИ (ТОЛЬКО ДЛЯ АДМИНА)
# ============================================================================

# Обработка кнопки "⭐ Специальные" (только для админа)
@dp.message(F.text == "⭐ Специальные")
async def handle_special_button(message: types.Message):
    user_id = str(message.from_user.id)
    
    if user_id != ADMIN_ID:
        await message.answer("⛔ Эта функция только для администратора")
        return
    
    await message.answer(
        "⭐ Управление специальными пользователями\n\n"
        "Специальные пользователи отмечаются автоматически каждый день.\n"
        "Они не видны модератору (начальнику курса).\n\n"
        "Выберите действие:",
        reply_markup=get_admin_special_keyboard()
    )

# Обработка кнопки "◀️ Назад" в режиме управления специальными пользователями
@dp.message(F.text == "◀️ Назад")
async def handle_back_button(message: types.Message):
    user_id = str(message.from_user.id)
    
    if user_id != ADMIN_ID:
        await message.answer("⛔ Эта функция только для администратора")
        return
    
    await message.answer(
        "Возвращаюсь в главное меню...",
        reply_markup=get_admin_keyboard()
    )

# Обработка кнопки "📋 Список специальных"
@dp.message(F.text == "📋 Список специальных")
async def handle_special_list_button(message: types.Message):
    user_id = str(message.from_user.id)
    
    if user_id != ADMIN_ID:
        await message.answer("⛔ Эта функция только для администратора")
        return
    
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    # Получаем список специальных пользователей
    cursor.execute("""
        SELECT full_name, telegram_username, phone, telegram_id, authorized
        FROM users 
        WHERE is_special = 1 AND is_admin = 0 AND is_moderator = 0
        ORDER BY full_name
    """)
    
    special_users = cursor.fetchall()
    conn.close()
    
    if not special_users:
        await message.answer(
            "📭 Специальных пользователей нет.\n\n"
            "Используйте кнопку '➕ Добавить специального', чтобы добавить пользователя, "
            "который будет отмечаться автоматически.",
            reply_markup=get_admin_special_keyboard()
        )
        return
    
    # Формируем список
    user_list = "⭐ СПЕЦИАЛЬНЫЕ ПОЛЬЗОВАТЕЛИ:\n\n"
    user_list += "Эти пользователи отмечаются автоматически каждый день.\n"
    user_list += "У модератора они отображаются как обычные авторизованные пользователи (✅).\n\n"
    
    for i, (full_name, telegram_username, phone, telegram_id, authorized) in enumerate(special_users, 1):
        # Форматируем ФИО
        formatted_name = full_name if full_name and str(full_name).lower() != 'nan' else "❓ Нет имени"
        
        # Форматируем Telegram username
        formatted_username = "—"
        if telegram_username and str(telegram_username).lower() not in ['nan', 'none', '']:
            clean_username = str(telegram_username).strip()
            if clean_username.startswith('@'):
                formatted_username = clean_username
            else:
                formatted_username = f"@{clean_username}"
        
        # Форматируем номер телефона
        formatted_phone = "—"
        if phone and str(phone).lower() not in ['nan', 'none', '']:
            clean_phone = str(phone).strip()
            if len(clean_phone) == 11 and clean_phone.startswith('7'):
                formatted_phone = f"+7 ({clean_phone[1:4]}) {clean_phone[4:7]}-{clean_phone[7:9]}-{clean_phone[9:]}"
            elif len(clean_phone) == 10:
                formatted_phone = f"+7 ({clean_phone[0:3]}) {clean_phone[3:6]}-{clean_phone[6:8]}-{clean_phone[8:]}"
            elif len(clean_phone) >= 10:
                formatted_phone = clean_phone
        
        # Формируем запись о пользователе
        user_entry = f"⭐ {i}. {formatted_name}\n"
        user_entry += f"   👤 {formatted_username}\n"
        user_entry += f"   📞 {formatted_phone}\n"
        if telegram_id:
            user_entry += f"   🆔 {telegram_id}\n"
        user_entry += "\n"
        
        user_list += user_entry
    
    await message.answer(
        user_list,
        reply_markup=get_admin_special_keyboard()
    )

# Обработка кнопки "➕ Добавить специального"
# Обработка кнопки "➕ Добавить специального"
@dp.message(F.text == "➕ Добавить специального")
async def handle_add_special_button(message: types.Message):
    user_id = str(message.from_user.id)
    
    if user_id != ADMIN_ID:
        await message.answer("⛔ Эта функция только для администратора")
        return
    
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    # Получаем список обычных авторизованных пользователей (без спецпользователей и админов)
    cursor.execute("""
        SELECT full_name, telegram_username, phone 
        FROM users 
        WHERE authorized = 1 
        AND is_special = 0 
        AND is_admin = 0 
        AND is_moderator = 0
        AND full_name IS NOT NULL 
        AND full_name != ''
        ORDER BY full_name
    """)
    
    users = cursor.fetchall()
    conn.close()
    
    if not users:
        await message.answer(
            "📭 Нет обычных пользователей для добавления в специальные.\n"
            "Сначала пользователи должны авторизоваться через /start.",
            reply_markup=get_admin_special_keyboard()
        )
        return
    
    # Создаем клавиатуру с именами пользователей
    keyboard_buttons = []
    
    for full_name, username, phone in users:
        # Обрезаем длинные имена
        display_name = full_name if len(full_name) <= 20 else full_name[:17] + "..."
        keyboard_buttons.append([KeyboardButton(text=f"⭐ {display_name}")])
    
    # Добавляем кнопку отмены
    keyboard_buttons.append([KeyboardButton(text="🚫 Отмена")])
    
    await message.answer(
        "⭐ Выберите пользователя, которому нужно добавить автоматическую отметку:\n\n"
        "Этот пользователь будет отмечаться автоматически каждый день.\n"
        "У админа он будет отображаться со звездочкой ⭐\n"
        "У модератора он будет отображаться как обычный пользователь ✅",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=keyboard_buttons,
            resize_keyboard=True,
            one_time_keyboard=True
        )
    )


# Обработка кнопки "🗑️ Удалить специального"
@dp.message(F.text == "🗑️ Удалить специального")
async def handle_remove_special_button(message: types.Message):
    user_id = str(message.from_user.id)
    
    if user_id != ADMIN_ID:
        await message.answer("⛔ Эта функция только для администратора")
        return
    
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    # Получаем список специальных пользователей
    cursor.execute("""
        SELECT id, full_name 
        FROM users 
        WHERE is_special = 1 AND is_admin = 0
        ORDER BY full_name
    """)
    
    special_users = cursor.fetchall()
    conn.close()
    
    if not special_users:
        await message.answer(
            "📭 Специальных пользователей нет.",
            reply_markup=get_admin_special_keyboard()
        )
        return
    
    # Создаем клавиатуру с именами специальных пользователей
    keyboard_buttons = []
    
    for user_id, full_name in special_users:
        # Обрезаем длинные имена
        display_name = full_name if len(full_name) <= 20 else full_name[:17] + "..."
        keyboard_buttons.append([KeyboardButton(text=f"❌ {display_name}")])
    
    # Добавляем кнопку отмены
    keyboard_buttons.append([KeyboardButton(text="🚫 Отмена")])
    
    await message.answer(
        "🗑️ Выберите пользователя, которого нужно удалить из специальных:\n\n"
        "Это уберет автоматическую отметку, но не удалит пользователя из базы.",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=keyboard_buttons,
            resize_keyboard=True,
            one_time_keyboard=True
        )
    )

# Обработка выбора пользователя для добавления в специальные
@dp.message(F.text.startswith("⭐ "))
async def process_add_special_user(message: types.Message):
    user_id = str(message.from_user.id)
    
    if user_id != ADMIN_ID:
        await message.answer("⛔ Эта функция только для администратора")
        return
    
    # Извлекаем имя из текста кнопки
    selected_text = message.text[2:].strip()  # Убираем "⭐ "
    
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    try:
        # Ищем пользователя по имени (точное или частичное совпадение)
        cursor.execute("""
            SELECT id, full_name, telegram_username, phone 
            FROM users 
            WHERE full_name LIKE ? 
            AND is_special = 0 
            AND is_admin = 0 
            AND is_moderator = 0
        """, (f"%{selected_text}%",))
        
        user = cursor.fetchone()
        
        if not user:
            await message.answer(
                f"❌ Пользователь не найден или уже является специальным.",
                reply_markup=get_admin_special_keyboard()
            )
            return
        
        user_id_db, full_name, telegram_username, phone = user
        
        # Делаем пользователя специальным
        today = datetime.now(TIMEZONE).date()
        
        cursor.execute('''
            UPDATE users 
            SET is_special = 1,
                morning_check = 1,
                evening_check = 1,
                last_morning_date = ?,
                last_evening_date = ?,
                imported = 1  -- Помечаем как импортированного для модератора
            WHERE id = ?
        ''', (today, today, user_id_db))
        
        conn.commit()
        
        # Форматируем телефон для отображения
        formatted_phone = "—"
        if phone and str(phone).lower() not in ['nan', 'none', '']:
            clean_phone = str(phone).strip()
            if len(clean_phone) == 11 and clean_phone.startswith('7'):
                formatted_phone = f"+7 ({clean_phone[1:4]}) {clean_phone[4:7]}-{clean_phone[7:9]}-{clean_phone[9:]}"
            elif len(clean_phone) >= 10:
                formatted_phone = clean_phone
        
        # Форматируем username
        formatted_username = "—"
        if telegram_username and str(telegram_username).lower() not in ['nan', 'none', '']:
            clean_username = str(telegram_username).strip()
            if clean_username.startswith('@'):
                formatted_username = clean_username
            else:
                formatted_username = f"@{clean_username}"
        
        await message.answer(
            f"✅ Пользователь успешно добавлен в специальные!\n\n"
            f"📝 ФИО: {full_name}\n"
            f"👤 Telegram: {formatted_username}\n"
            f"📞 Телефон: {formatted_phone}\n\n"
            f"⭐ Теперь этот пользователь будет отмечаться автоматически каждый день.\n"
            f"📋 У админа он будет отображаться как ⭐\n"
            f"✅ У модератора он будет отображаться как ✅",
            reply_markup=get_admin_special_keyboard()
        )
        
    except Exception as e:
        logger.error(f"Ошибка добавления специального пользователя: {e}")
        await message.answer(
            f"❌ Ошибка при добавлении пользователя: {str(e)[:100]}",
            reply_markup=get_admin_special_keyboard()
        )
    finally:
        conn.close()

# Обработка кнопки "🗑️ Удалить специального"
@dp.message(F.text == "🗑️ Удалить специального")
async def handle_remove_special_button(message: types.Message):
    user_id = str(message.from_user.id)
    
    if user_id != ADMIN_ID:
        await message.answer("⛔ Эта функция только для администратора")
        return
    
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    # Получаем список специальных пользователей
    cursor.execute("""
        SELECT id, full_name 
        FROM users 
        WHERE is_special = 1 AND is_admin = 0 AND is_moderator = 0
        ORDER BY full_name
    """)
    
    special_users = cursor.fetchall()
    conn.close()
    
    if not special_users:
        await message.answer(
            "📭 Специальных пользователей нет.",
            reply_markup=get_admin_special_keyboard()
        )
        return
    
    # Создаем клавиатуру с именами специальных пользователей
    keyboard_buttons = []
    
    for user_id_db, full_name in special_users:
        # Обрезаем длинные имена
        display_name = full_name if len(full_name) <= 20 else full_name[:17] + "..."
        keyboard_buttons.append([KeyboardButton(text=f"❌ {display_name}")])
    
    # Добавляем кнопку отмены
    keyboard_buttons.append([KeyboardButton(text="🚫 Отмена")])
    
    await message.answer(
        "🗑️ Выберите специального пользователя для удаления:\n\n"
        "Это уберет автоматическую отметку.\n"
        "Пользователь останется в базе как обычный авторизованный пользователь.",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=keyboard_buttons,
            resize_keyboard=True,
            one_time_keyboard=True
        )
    )

@dp.message(F.text.startswith("❌ "))
async def process_remove_special_user(message: types.Message):
    user_id = str(message.from_user.id)
    
    if user_id != ADMIN_ID:
        await message.answer("⛔ Эта функция только для администратора")
        return
    
    # Извлекаем имя из текста кнопки
    selected_text = message.text[2:].strip()  # Убираем "❌ "
    
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    try:
        # Ищем специального пользователя по имени
        cursor.execute("""
            SELECT id, full_name, telegram_username 
            FROM users 
            WHERE is_special = 1 AND is_admin = 0 AND full_name LIKE ?
        """, (f"%{selected_text}%",))
        
        user = cursor.fetchone()
        
        if not user:
            await message.answer(
                f"❌ Пользователь не найден.",
                reply_markup=get_admin_special_keyboard()
            )
            return
        
        # Удаляем статус специального пользователя
        cursor.execute('''
            UPDATE users 
            SET is_special = 0,
                morning_check = 0,
                evening_check = 0,
                last_morning_date = NULL,
                last_evening_date = NULL
            WHERE id = ?
        ''', (user[0],))
        
        conn.commit()
        
        await message.answer(
            f"✅ Пользователь '{user[1]}' больше не является специальным.\n"
            f"Теперь он будет отмечаться как обычный пользователь.",
            reply_markup=get_admin_special_keyboard()
        )
        
    except Exception as e:
        logger.error(f"Ошибка удаления специального пользователя: {e}")
        await message.answer(
            f"❌ Ошибка при удалении пользователя: {str(e)[:100]}",
            reply_markup=get_admin_special_keyboard()
        )
    finally:
        conn.close()

# Обработка кнопки отмены при удалении
@dp.message(F.text == "🚫 Отмена")
async def handle_cancel_special_operation(message: types.Message):
    user_id = str(message.from_user.id)
    
    if user_id != ADMIN_ID:
        await message.answer("⛔ Эта функция только для администратора")
        return
    
    await message.answer(
        "❌ Операция отменена.",
        reply_markup=get_admin_special_keyboard()
    )

# ============================================================================
# КОНЕЦ УПРАВЛЕНИЯ СПЕЦИАЛЬНЫМИ ПОЛЬЗОВАТЕЛЯМИ
# ============================================================================

# Функция обработки отметки - исправленная
@dp.message(F.text == "✅ Отметиться")
async def process_check(message: types.Message):
    user_id = message.from_user.id
    current_time = datetime.now(TIMEZONE)
    current_date = current_time.date()
    
    user_id_str = str(user_id)
    
    # Проверяем, является ли пользователь админом
    if user_id_str == ADMIN_ID:
        # Админ всегда отмечен автоматически
        is_morning = time(7, 0) <= current_time.time() <= time(7, 40)
        is_evening = time(18, 0) <= current_time.time() <= time(20, 40)
        
        if not (is_morning or is_evening):
            await message.answer(
                "❌ Время для отметки истекло или еще не наступило.\n\n"
                "Отметки принимаются:\n"
                "• Утро: 07:00 - 07:40\n"
                "• Вечер: 18:00 - 20:40\n\n"
                f"ℹ️ Вы как администратор всегда отмечены автоматически!",
                reply_markup=get_admin_keyboard()  # Админская клавиатура
            )
            return
        
        await message.answer(
            f"✅ Вы уже отмечены {'утром' if is_morning else 'вечером'} (автоматически)!\n"
            f"Как администратор вы всегда отмечаетесь автоматически.",
            reply_markup=get_admin_keyboard()  # Админская клавиатура
        )
        return
    
    # Проверяем, является ли пользователем модератором
    if user_id_str == MODERATOR_ID:
        # Модератор НЕ отмечается!
        is_morning = time(7, 0) <= current_time.time() <= time(7, 40)
        is_evening = time(18, 0) <= current_time.time() <= time(20, 40)
        
        if not (is_morning or is_evening):
            await message.answer(
                "❌ Время для отметки истекло или еще не наступило.\n\n"
                "Отметки принимаются:\n"
                "• Утро: 07:00 - 07:40\n"
                "• Вечер: 18:00 - 20:40\n\n"
                f"ℹ️ Вы как начальник курса НЕ отмечаетесь, а только наблюдаете за статистикой!",
                reply_markup=get_moderator_keyboard()  # Модераторская клавиатура
            )
            return
        
        await message.answer(
            f"👔 Вы как начальник курса НЕ отмечаетесь!\n"
            f"Вы наблюдаете за статистикой и получаете отчеты.\n",
            reply_markup=get_moderator_keyboard()  # Модераторская клавиатура
        )
        return
    
    # Для обычных пользователей - стандартная логика
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    cursor.execute("SELECT authorized, is_special FROM users WHERE telegram_id = ? AND is_admin = 0 AND is_moderator = 0", (user_id,))
    result = cursor.fetchone()
    
    if not result or not result[0]:
        await message.answer("❌ Вы не авторизованы. Используйте /start для авторизации.")
        conn.close()
        return
    
    # Проверяем, является ли пользователь специальным
    is_special = result[1]
    
    if is_special:
        # Для специальных пользователей показываем ТОЛЬКО кнопку "✅ Отметиться"
        keyboard = ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="✅ Отметиться")]
            ],
            resize_keyboard=True,
            one_time_keyboard=False
        )
        
        await message.answer(
            "✅ Вы всегда отмечены автоматически!\n"
            "Вы отмечаетесь автоматически каждый день.",
            reply_markup=keyboard
        )
        conn.close()
        return
    
    is_morning = time(7, 0) <= current_time.time() <= time(7, 40)
    is_evening = time(18, 0) <= current_time.time() <= time(20, 40)
    
    if not (is_morning or is_evening):
        # Для обычных пользователей показываем ТОЛЬКО кнопку "✅ Отметиться"
        keyboard = ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="✅ Отметиться")]
            ],
            resize_keyboard=True,
            one_time_keyboard=False
        )
        
        await message.answer(
            "❌ Время для отметки истекло или еще не наступило.\n\n"
            "Отметки принимаются:\n"
            "• Утро: 07:00 - 07:40\n"
            "• Вечер: 18:00 - 20:40",
            reply_markup=keyboard
        )
        conn.close()
        return
    
    # Обновляем отметку в зависимости от времени
    if is_morning:
        cursor.execute(
            "UPDATE users SET morning_check = 1, last_morning_date = ? WHERE telegram_id = ?",
            (current_date, user_id)
        )
        
        # После отметки показываем ТОЛЬКО кнопку "✅ Отметиться"
        keyboard = ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="✅ Отметиться")]
            ],
            resize_keyboard=True,
            one_time_keyboard=False
        )
        
        await message.answer("✅ Вы успешно отметились утром!", reply_markup=keyboard)
    elif is_evening:
        cursor.execute(
            "UPDATE users SET evening_check = 1, last_evening_date = ? WHERE telegram_id = ?",
            (current_date, user_id)
        )
        
        # После отметки показываем ТОЛЬКО кнопку "✅ Отметиться"
        keyboard = ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="✅ Отметиться")]
            ],
            resize_keyboard=True,
            one_time_keyboard=False
        )
        
        await message.answer("✅ Вы успешно отметились вечером!", reply_markup=keyboard)
    
    conn.commit()
    conn.close()

# Функция отправки утреннего напоминания - исправленная
async def send_morning_reminder():
    logger.info("Отправка утреннего напоминания...")
    
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    today = datetime.now(TIMEZONE).date()
    
    # 1. Автоматически отмечаем администратора
    cursor.execute(
        "UPDATE users SET morning_check = 1, last_morning_date = ? WHERE telegram_id = ?",
        (today, int(ADMIN_ID))
    )
    
    # 2. Автоматически отмечаем специальных пользователей
    cursor.execute(
        "UPDATE users SET morning_check = 1, last_morning_date = ? WHERE is_special = 1 AND is_admin = 0",
        (today,)
    )
    
    # 3. Сбрасываем утренние отметки у обычных пользователей
    cursor.execute(
        "UPDATE users SET morning_check = 0 WHERE is_admin = 0 AND is_moderator = 0 AND is_special = 0 AND authorized = 1"
    )
    
    conn.commit()
    
    # Получаем только обычных пользователей для напоминания
    cursor.execute("""
        SELECT telegram_id, full_name FROM users 
        WHERE telegram_id IS NOT NULL 
        AND authorized = 1 
        AND is_admin = 0 
        AND is_moderator = 0 
        AND is_special = 0
    """)
    users = cursor.fetchall()
    
    # Отправляем напоминания только обычным пользователям
    for user_id, full_name in users:
        try:
            # ТОЛЬКО кнопка "✅ Отметиться" для авторизованных пользователей
            keyboard = ReplyKeyboardMarkup(
                keyboard=[
                    [KeyboardButton(text="✅ Отметиться")]
                ],
                resize_keyboard=True,
                one_time_keyboard=False
            )
            
            await bot.send_message(
                user_id,
                f"🌅 Доброе утро, {full_name}! Пожалуйста, отметьтесь на сегодня.\n"
                "Время для отметки: до 07:40 по МСК",
                reply_markup=keyboard
            )
            await asyncio.sleep(0.05)
        except Exception as e:
            logger.error(f"Ошибка отправки пользователю {user_id}: {e}")
    
    conn.close()
    
    logger.info("Утренние напоминания отправлены")

# Функция отправки вечернего напоминания - исправленная
async def send_evening_reminder():
    logger.info("Отправка вечернего напоминания...")
    
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    today = datetime.now(TIMEZONE).date()
    
    # 1. Автоматически отмечаем администратора
    cursor.execute(
        "UPDATE users SET evening_check = 1, last_evening_date = ? WHERE telegram_id = ?",
        (today, int(ADMIN_ID))
    )
    
    # 2. Автоматически отмечаем специальных пользователей
    cursor.execute(
        "UPDATE users SET evening_check = 1, last_evening_date = ? WHERE is_special = 1 AND is_admin = 0",
        (today,)
    )
    
    # 3. Сбрасываем вечерние отметки у обычных пользователей
    cursor.execute(
        "UPDATE users SET evening_check = 0 WHERE is_admin = 0 AND is_moderator = 0 AND is_special = 0 AND authorized = 1"
    )
    
    conn.commit()
    
    # Получаем только обычных пользователей для напоминания
    cursor.execute("""
        SELECT telegram_id, full_name FROM users 
        WHERE telegram_id IS NOT NULL 
        AND authorized = 1 
        AND is_admin = 0 
        AND is_moderator = 0 
        AND is_special = 0
    """)
    users = cursor.fetchall()
    
    # Отправляем напоминания только обычным пользователям
    for user_id, full_name in users:
        try:
            # ТОЛЬКО кнопка "✅ Отметиться" для авторизованных пользователей
            keyboard = ReplyKeyboardMarkup(
                keyboard=[
                    [KeyboardButton(text="✅ Отметиться")]
                ],
                resize_keyboard=True,
                one_time_keyboard=False
            )
            
            await bot.send_message(
                user_id,
                f"🌃 Добрый вечер, {full_name}! Пожалуйста, отметьтесь.\n"
                "Время для отметки: до 20:40 по МСК",
                reply_markup=keyboard
            )
            await asyncio.sleep(0.05)
        except Exception as e:
            logger.error(f"Ошибка отправки пользователю {user_id}: {e}")
    
    conn.close()
    
    logger.info("Вечерние напоминания отправлены")

# Функция генерации отчета - ИСПРАВЛЕННАЯ ВЕРСИЯ
async def generate_report(is_morning: bool):
    logger.info("Генерация отчета...")
    
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    current_date = datetime.now(TIMEZONE).date()
    
    if is_morning:
        # Отчет за утро - ВКЛЮЧАЕМ специальных пользователей в статистику
        cursor.execute("""
            SELECT COUNT(*) FROM users 
            WHERE morning_check = 1 AND last_morning_date = ? 
            AND authorized = 1 AND is_admin = 0 AND is_moderator = 0
        """, (current_date,))
        checked_count = cursor.fetchone()[0]
        
        cursor.execute("""
            SELECT COUNT(*) FROM users 
            WHERE telegram_id IS NOT NULL AND authorized = 1 
            AND is_admin = 0 AND is_moderator = 0
        """)
        active_users = cursor.fetchone()[0]
        
        # Неотметившиеся - ВКЛЮЧАЕМ всех, но специальные всегда отмечены
        cursor.execute("""
            SELECT full_name, telegram_username, phone, telegram_id FROM users 
            WHERE (morning_check = 0 OR last_morning_date != ?) 
            AND telegram_id IS NOT NULL AND authorized = 1 
            AND is_admin = 0 AND is_moderator = 0
            ORDER BY full_name
        """, (current_date,))
        not_checked = cursor.fetchall()
        
        period = "утро"
    else:
        # Отчет за вечер - ВКЛЮЧАЕМ специальных пользователей в статистику
        cursor.execute("""
            SELECT COUNT(*) FROM users 
            WHERE evening_check = 1 AND last_evening_date = ? 
            AND authorized = 1 AND is_admin = 0 AND is_moderator = 0
        """, (current_date,))
        checked_count = cursor.fetchone()[0]
        
        cursor.execute("""
            SELECT COUNT(*) FROM users 
            WHERE telegram_id IS NOT NULL AND authorized = 1 
            AND is_admin = 0 AND is_moderator = 0
        """)
        active_users = cursor.fetchone()[0]
        
        # Неотметившиеся - ВКЛЮЧАЕМ всех, но специальные всегда отмечены
        cursor.execute("""
            SELECT full_name, telegram_username, phone, telegram_id FROM users 
            WHERE (evening_check = 0 OR last_evening_date != ?) 
            AND telegram_id IS NOT NULL AND authorized = 1 
            AND is_admin = 0 AND is_moderator = 0
            ORDER BY full_name
        """, (current_date,))
        not_checked = cursor.fetchall()
        
        period = "вечер"
    
    conn.close()
    
    # Формируем общий отчет
    report = f"📊 ОТЧЕТ ЗА {period.upper()} ({current_date})\n\n"
    report += f"👥 Всего активных курсантов: {active_users}\n"
    report += f"✅ Отметилось курсантов: {checked_count}\n"
    report += f"❌ Не отметилось: {len(not_checked)}\n"
    
    # Информация о неотметившихся
    if not_checked:
        report += f"\n📋 СПИСОК НЕОТМЕТИВШИХСЯ:\n"
        for i, (full_name, telegram_username, phone, telegram_id) in enumerate(not_checked, 1):
            # Форматируем username
            formatted_username = "—"
            if telegram_username and str(telegram_username).lower() not in ['nan', 'none', '']:
                clean_username = str(telegram_username).strip()
                if clean_username.startswith('@'):
                    formatted_username = clean_username
                else:
                    formatted_username = f"@{clean_username}"
            
            # Форматируем номер телефона
            formatted_phone = "—"
            if phone and str(phone).lower() not in ['nan', 'none', '']:
                clean_phone = str(phone).strip()
                if len(clean_phone) == 11 and clean_phone.startswith('7'):
                    formatted_phone = f"+7 ({clean_phone[1:4]}) {clean_phone[4:7]}-{clean_phone[7:9]}-{clean_phone[9:]}"
                elif len(clean_phone) == 10:
                    formatted_phone = f"+7 ({clean_phone[0:3]}) {clean_phone[3:6]}-{clean_phone[6:8]}-{clean_phone[8:]}"
                elif len(clean_phone) >= 10:
                    formatted_phone = clean_phone
            
            # Добавляем информацию о пользователе
            report += f"{i}. {full_name}\n"
            report += f"   👤 {formatted_username}\n"
            report += f"   📞 {formatted_phone}\n"
            if telegram_id:
                report += f"   🆔 {telegram_id}\n"
            report += "\n"
    else:
        report += f"\n🎉 Все активные курсанты отметились!"
    
    return report

# Функция отправки утреннего отчета
async def send_morning_report():
    try:
        report = await generate_report(is_morning=True)
        # Отправляем отчет админу
        await bot.send_message(ADMIN_ID, report)
        # Отправляем отчет модератору
        await bot.send_message(MODERATOR_ID, report)
        logger.info("Утренний отчет отправлен")
    except Exception as e:
        logger.error(f"Ошибка отправки утреннего отчета: {e}")

# Функция отправки вечернего отчета
async def send_evening_report():
    try:
        report = await generate_report(is_morning=False)
        # Отправляем отчет админу
        await bot.send_message(ADMIN_ID, report)
        # Отправляем отчет модератору
        await bot.send_message(MODERATOR_ID, report)
        logger.info("Вечерний отчет отправлен")
    except Exception as e:
        logger.error(f"Ошибка отправки вечернего отчета: {e}")

# Настройка планировщика
def setup_scheduler():
    # Утреннее напоминание в 07:00
    scheduler.add_job(
        send_morning_reminder,
        CronTrigger(hour=7, minute=0, timezone=TIMEZONE),
        id="morning_reminder"
    )
    
    # Утренний отчет в 07:40
    scheduler.add_job(
        send_morning_report,
        CronTrigger(hour=7, minute=40, timezone=TIMEZONE),
        id="morning_report"
    )
    
    # Вечернее напоминание в 18:00
    scheduler.add_job(
        send_evening_reminder,
        CronTrigger(hour=18, minute=0, timezone=TIMEZONE),
        id="evening_reminder"
    )
    
    # Вечерний отчет в 20:40
    scheduler.add_job(
        send_evening_report,
        CronTrigger(hour=20, minute=40, timezone=TIMEZONE),
        id="evening_report"
    )
    
    scheduler.start()
    logger.info("Планировщик запущен")

# Функция для очистки дубликатов
async def cleanup_duplicates():
    """Удаляет дубликаты пользователей"""
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    try:
        # 1. Удаляем дубликаты модераторов (оставляем только одного)
        cursor.execute("""
            DELETE FROM users 
            WHERE id NOT IN (
                SELECT MIN(id) 
                FROM users 
                WHERE is_moderator = 1
                GROUP BY telegram_id
                HAVING telegram_id IS NOT NULL
            )
            AND is_moderator = 1
        """)
        
        deleted_moderators = cursor.rowcount
        if deleted_moderators > 0:
            logger.info(f"Удалено {deleted_moderators} дубликатов модераторов")
        
        # 2. Удаляем дубликаты по full_name (оставляем первую запись)
        cursor.execute("""
            DELETE FROM users 
            WHERE id NOT IN (
                SELECT MIN(id) 
                FROM users 
                WHERE full_name IS NOT NULL AND full_name != ''
                GROUP BY full_name
            )
            AND is_admin = 0 AND is_moderator = 0
        """)
        
        deleted_users = cursor.rowcount
        if deleted_users > 0:
            logger.info(f"Удалено {deleted_users} дубликатов пользователей")
        
        # 3. Удаляем записи с NULL или пустым full_name
        cursor.execute("""
            DELETE FROM users 
            WHERE (full_name IS NULL OR full_name = '')
            AND is_admin = 0 AND is_moderator = 0
        """)
        
        deleted_empty = cursor.rowcount
        if deleted_empty > 0:
            logger.info(f"Удалено {deleted_empty} записей без имени")
        
        # 4. Удаляем дубликаты Ермакова В.Е.
        cursor.execute("""
            SELECT full_name, COUNT(*) as count 
            FROM users 
            WHERE full_name LIKE '%Ермаков%' 
            GROUP BY full_name 
            HAVING count > 1
        """)
        
        ermakov_duplicates = cursor.fetchall()
        for full_name, count in ermakov_duplicates:
            logger.warning(f"Найдено {count} дубликатов для {full_name}")
            
            # Оставляем только запись с правильным telegram_id
            cursor.execute("""
                DELETE FROM users 
                WHERE full_name = ? 
                AND telegram_id != ?
                AND is_admin = 0
            """, (full_name, int(ADMIN_ID)))
            
            deleted_ermakov = cursor.rowcount
            if deleted_ermakov > 0:
                logger.info(f"Удалено {deleted_ermakov} дубликатов для {full_name}")
        
        conn.commit()
        
        total_deleted = deleted_moderators + deleted_users + deleted_empty
        if total_deleted > 0:
            logger.info(f"Всего удалено {total_deleted} дубликатов")
        else:
            logger.info("Дубликатов не найдено")
            
    except Exception as e:
        logger.error(f"Ошибка при очистке дубликатов: {e}")
        conn.rollback()
    finally:
        conn.close()

async def cleanup_moderators():
    """Удаляет дубликаты модераторов и оставляет только одного"""
    conn = sqlite3.connect('attendance.db')
    cursor = conn.cursor()
    
    try:
        # Получаем всех модераторов
        cursor.execute("""
            SELECT id, telegram_id, telegram_username, full_name, phone 
            FROM users 
            WHERE is_moderator = 1
            ORDER BY id
        """)
        
        moderators = cursor.fetchall()
        
        if len(moderators) <= 1:
            logger.info("Дубликатов модераторов не найдено")
            return True, len(moderators)
        
        logger.warning(f"Найдено {len(moderators)} модераторов")
        
        # Находим правильного модератора (с telegram_id = MODERATOR_ID)
        correct_moderator = None
        for moderator in moderators:
            mod_id, telegram_id, username, full_name, phone = moderator
            if telegram_id == int(MODERATOR_ID):
                correct_moderator = moderator
                break
        
        if not correct_moderator:
            logger.error("Не найден правильный модератор с telegram_id = MODERATOR_ID")
            return False, 0
        
        # Удаляем всех модераторов кроме правильного
        correct_id = correct_moderator[0]
        
        cursor.execute("""
            DELETE FROM users 
            WHERE is_moderator = 1 
            AND id != ?
        """, (correct_id,))
        
        deleted_count = cursor.rowcount
        conn.commit()
        
        logger.info(f"Удалено {deleted_count} дубликатов модераторов")
        logger.info(f"Оставлен 1 модератор (ID: {correct_id})")
        
        return True, 1
        
    except Exception as e:
        logger.error(f"Ошибка очистки модераторов: {e}")
        conn.rollback()
        return False, 0
    finally:
        conn.close()

async def main():
    # Удаляем старую базу данных для пересоздания (если нужно)
    if os.path.exists('attendance.db'):
        # Будьте осторожны с этой строкой - она удалит все данные!
        # Убедитесь, что это безопасно для вашего случая
        # os.remove('attendance.db')
        # logger.info("Удалена старая база данных")
        pass
    
    init_db()
    
    os.makedirs('temp', exist_ok=True)
    os.makedirs('backups', exist_ok=True)
    
    # Очищаем дубликаты перед началом работы
    await cleanup_duplicates()
    
    setup_scheduler()
    
     # Автоимпорт при запуске
    excel_file = find_excel_file()
    if excel_file:
        logger.info(f"Найден Excel файл при запуске: {excel_file}")
        try:
            result = await import_from_local_excel()
            if result['success']:
                logger.info(f"Автоимпорт выполнен: {result['imported']} новых, {result['updated']} обновлено")
                logger.info(f"Всего импортировано из Excel: {result['total_imported']} пользователей")
            else:
                logger.warning(f"Автоимпорт не удался: {result['error']}")
        except Exception as e:
            logger.error(f"Ошибка автоимпорта: {e}")
    
    # Запуск бота с обработкой ошибок
    while True:
        try:
            logger.info("Запускаю бота...")
            await dp.start_polling(bot, skip_updates=True)
        except Exception as e:
            logger.error(f"Ошибка в боте: {e}")
            logger.info("Перезапуск через 10 секунд...")
            await asyncio.sleep(10)

if __name__ == "__main__":
    asyncio.run(main())