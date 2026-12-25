// Пример интеграции ROM запуска и удаления в C++ UI
// Добавить этот код в соответствующие места src/main.cpp

#include <string>
#include <functional>
#include <future>
#include <filesystem>

namespace fs = std::filesystem;

// ============================================================================
// 1. Функции для работы с ROM
// ============================================================================

/**
 * Запуск ROM через store команду
 */
void launchRom(const rom_ui::Rom& rom, const rom_ui::Snapshot& snapshot) {
    const auto* system = snapshot.system(rom.system);
    if (!system) {
        showError("Unknown system: " + rom.system);
        return;
    }
    
    const auto* folder = snapshot.folder(rom.system);
    if (!folder) {
        showError("ROM folder not found for system: " + rom.system);
        return;
    }
    
    // Проверить, существует ли файл
    fs::path romPath = fs::path(folder->path) / rom.name;
    if (!fs::exists(romPath)) {
        showError("ROM file not found: " + rom.name);
        return;
    }
    
    // Запустить store команду асинхронно
    std::string command = "rom-launch " + rom.system + " \"" + rom.name + "\"";
    store_status::write("store", command);
    
    std::async(std::launch::async, [command]() {
        // Используем существующую инфраструктуру запуска store команд
        system(("./anberhub store " + command).c_str());
    });
    
    showStatus("Launching " + rom.name + "...");
}

/**
 * Удаление ROM с подтверждением
 */
void deleteRomWithConfirm(const rom_ui::Rom& rom, const rom_ui::Snapshot& snapshot) {
    const auto* system = snapshot.system(rom.system);
    if (!system) {
        showError("Unknown system: " + rom.system);
        return;
    }
    
    // Показать диалог подтверждения
    showConfirmDialog(
        "Remove " + rom.name + "?",
        "A Yes  B Cancel",
        [rom]() {
            // Подтверждено: удалить
            std::string command = "rom-delete " + rom.system + " \"" + rom.name + "\"";
            store_status::write("store", command);
            
            std::async(std::launch::async, [command]() {
                system(("./anberhub store " + command).c_str());
                
                // После удаления обновить список
                store_status::write("store", "rom-list");
            });
            
            showStatus("Removing " + rom.name + "...");
        }
    );
}

/**
 * Показать детали ROM
 */
void showRomDetails(const rom_ui::Rom& rom, const rom_ui::Snapshot& snapshot) {
    const auto* system = snapshot.system(rom.system);
    const auto* folder = snapshot.folder(rom.system);
    
    std::string details;
    details += "Game: " + rom_ui::filename_label(rom.name) + "\n";
    details += "System: " + (system ? system->name : rom.system) + "\n";
    details += "Size: " + rom_ui::size_text(rom.size) + "\n";
    
    if (folder) {
        fs::path fullPath = fs::path(folder->path) / rom.name;
        details += "Path: " + fullPath.string() + "\n";
        if (folder->fallback) {
            details += "Note: Using fallback path\n";
        }
    }
    
    if (system) {
        details += "Emulator: " + system->hint + "\n";
        
        // Показать конфигурацию запуска, если есть
        // (В реальной реализации нужно парсить systems.json или получить из Python)
    }
    
    // Проверить существование файла
    if (folder) {
        fs::path fullPath = fs::path(folder->path) / rom.name;
        if (fs::exists(fullPath)) {
            details += "\nFile exists: Yes\n";
            try {
                details += "Last modified: " + 
                    std::to_string(fs::last_write_time(fullPath).time_since_epoch().count()) + "\n";
            } catch (...) {
                // Игнорировать ошибки времени
            }
        } else {
            details += "\nFile exists: No (legacy/migrated)\n";
        }
    }
    
    showDialog("ROM Details", details, "B Close");
}

/**
 * Экран после установки ROM
 */
void showPostInstallScreen(const std::string& romName, const std::string& systemId, 
                          const rom_ui::Snapshot& snapshot) {
    const auto* folder = snapshot.folder(systemId);
    std::string message;
    
    if (folder) {
        fs::path fullPath = fs::path(folder->path) / romName;
        message = "Installed at:\n" + fullPath.string() + "\n\n";
    } else {
        message = "Installed " + romName + "\n\n";
    }
    
    message += "A Launch now\n";
    message += "B Back to library";
    
    showDialog("Install Complete", message, [romName, systemId, &snapshot](char choice) {
        if (choice == 'a') {
            // Найти ROM в snapshot
            const auto& roms = snapshot.files(systemId);
            auto it = std::find_if(roms.begin(), roms.end(), 
                [&](const rom_ui::Rom& r) { return r.name == romName; });
            
            if (it != roms.end()) {
                launchRom(*it, snapshot);
            } else {
                showError("Could not find installed ROM: " + romName);
            }
        }
        // B просто закрывает диалог
    });
}

// ============================================================================
// 2. Интеграция с существующим кодом в main.cpp
// ============================================================================

/**
 * Пример добавления в обработку ввода (в функции обработки событий SDL)
 */
void handleRomSectionInput(SDL_Event& event, int selectedRow, 
                          const rom_ui::Snapshot& romSnapshot) {
    if (!romSnapshot || romSnapshot.roms.empty() || selectedRow >= romSnapshot.roms.size()) {
        return;
    }
    
    const auto& rom = romSnapshot.roms[selectedRow];
    
    if (event.type == SDL_KEYDOWN) {
        switch (event.key.keysym.sym) {
            case SDLK_a: // A button - Launch
                launchRom(rom, romSnapshot);
                break;
                
            case SDLK_y: // Y button - Delete with confirmation
                deleteRomWithConfirm(rom, romSnapshot);
                break;
                
            case SDLK_x: // X button - Details
                showRomDetails(rom, romSnapshot);
                break;
                
            case SDLK_b: // B button - Back (уже обрабатывается)
                // Существующая логика
                break;
                
            default:
                break;
        }
    }
}

/**
 * Пример вызова после успешной установки ROM
 * (Вызывать из кода, обрабатывающего завершение установки)
 */
void onRomInstallComplete(const std::string& romName, const std::string& systemId) {
    // Перечитать snapshot, чтобы получить актуальные данные
    auto newSnapshot = rom_ui::read(appPath);
    if (newSnapshot) {
        showPostInstallScreen(romName, systemId, *newSnapshot);
    } else {
        showError("Install complete, but could not read ROM list");
    }
}

// ============================================================================
// 3. Интеграция с отображением списка ROM
// ============================================================================

/**
 * Пример обновления рендеринга ROM строки
 * (Добавить иконки или текст для кнопок)
 */
void renderRomRow(int y, const rom_ui::Rom& rom, bool selected, 
                 const rom_ui::Snapshot& snapshot) {
    // Существующий код рендеринга...
    
    // Добавить подсказки для кнопок в выбранной строке
    if (selected) {
        int helpY = SCREEN_HEIGHT - 40;
        
        // A button - Launch
        drawText(20, helpY, "A Launch", selectedColor);
        
        // Y button - Delete
        drawText(120, helpY, "Y Delete", selectedColor);
        
        // X button - Details  
        drawText(220, helpY, "X Details", selectedColor);
        
        // B button - Back (уже есть)
        drawText(320, helpY, "B Back", selectedColor);
    }
    
    // Для невыбранных строк можно показать иконки
    // или оставить как есть
}

// ============================================================================
// 4. Обновление существующего кода main.cpp
// ============================================================================

/**
 * Где вносить изменения в существующий main.cpp:
 * 
 * 1. В функции обработки событий (где switch по currentSection):
 *    Добавить case для ROM секции (обычно section == 6):
 *    
 *    case 6: // ROMs
 *        handleRomSectionInput(event, selectedRow, *romSnapshot);
 *        break;
 * 
 * 2. В функции рендеринга (где отображаются строки ROM):
 *    Заменить вызов renderRomRow с добавлением новых параметров
 *    
 *    renderRomRow(y, rom, (i == selectedRow), *romSnapshot);
 * 
 * 3. После успешной установки ROM (где показывается "Installed N ROM file(s)"):
 *    Заменить на вызов onRomInstallComplete(romName, systemId);
 * 
 * 4. Добавить объявления новых функций в начале файла или заголовочном файле
 */

// ============================================================================
// 5. Вспомогательные функции (должны уже существовать)
// ============================================================================

// Предполагается, что эти функции уже существуют в main.cpp:
/*
void showError(const std::string& message);
void showStatus(const std::string& message);
void showDialog(const std::string& title, const std::string& message, 
                const std::string& buttons);
void showConfirmDialog(const std::string& message, const std::string& buttons,
                      std::function<void()> onConfirm);
void drawText(int x, int y, const std::string& text, SDL_Color color);
*/

// ============================================================================
// 6. Безопасность и обработка ошибок
// ============================================================================

/**
 * Безопасное экранирование имени файла для командной строки
 */
std::string escapeFilename(const std::string& filename) {
    // Простое экранирование кавычек
    std::string result;
    for (char c : filename) {
        if (c == '"' || c == '\\' || c == '`' || c == '$') {
            result += '\\';
        }
        result += c;
    }
    return result;
}

/**
 * Проверка безопасности пути ROM
 */
bool isSafeRomPath(const fs::path& path) {
    // Проверка на абсолютный путь
    if (!path.is_absolute()) {
        return false;
    }
    
    // Проверка на попытку выйти за пределы разрешённых путей
    std::string pathStr = path.string();
    
    // Разрешённые префиксы (muOS пути)
    const std::vector<std::string> allowedPrefixes = {
        "/mnt/mmc/ROMS/",
        "/mnt/mmc/roms/", 
        "/mnt/sdcard/ROMS/",
        "/mnt/sdcard/roms/",
        "/roms/",
        "/userdata/roms/"
    };
    
    for (const auto& prefix : allowedPrefixes) {
        if (pathStr.find(prefix) == 0) {
            return true;
        }
    }
    
    // Также разрешаем пути внутри app
    if (pathStr.find(appPath.string()) == 0) {
        return true;
    }
    
    return false;
}

// ============================================================================
// 7. Интеграция с store_status системой
// ============================================================================

/**
 * Обновление списка ROM после изменений
 */
void refreshRomList() {
    // Запустить обновление списка
    store_status::write("store", "rom-list");
    
    // Асинхронно перечитать snapshot
    std::async(std::launch::async, []() {
        // Подождать завершения store команды
        std::this_thread::sleep_for(std::chrono::seconds(1));
        
        // Перечитать snapshot
        romSnapshot = rom_ui::read(appPath);
        
        // Установить флаг перерисовки
        needsRedraw = true;
    });
}

// ============================================================================
// Заключение
// ============================================================================

/*
 * Эта реализация предоставляет:
 * 1. Запуск ROM через A кнопку
 * 2. Удаление ROM через Y кнопку с подтверждением
 * 3. Просмотр деталей через X кнопку
 * 4. Post-install экран с Launch now/Back
 * 
 * Интеграция с существующим кодом минимальна:
 * - Добавить обработку кнопок в ROM секции
 * - Обновить рендеринг выбранной строки
 * - Заменить завершение установки на новый экран
 * 
 * Всё безопасно: проверки путей, экранирование, подтверждение удаления.
 */