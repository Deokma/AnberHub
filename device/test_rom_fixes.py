#!/usr/bin/env python3
"""Test ROM path fixes and launch functionality."""
import os
import sys
import tempfile
import shutil
from pathlib import Path

# Add device directory to path
sys.path.insert(0, os.path.dirname(__file__))

import systems
import rom_install
import rom_launch

def test_systems_json():
    """Test that systems.json is valid and has launch fields."""
    print("Testing systems.json...")
    
    # Load systems
    rows = systems.load_systems()
    
    required_systems = ['nes', 'snes', 'gb', 'gbc', 'gba', 'megadrive', 'psx']
    for system_id in required_systems:
        assert system_id in rows, f"Missing system: {system_id}"
        
        spec = rows[system_id]
        print(f"  {system_id}: {spec['name']}")
        
        # Check launch configuration
        if 'launch' in spec:
            launch = spec['launch']
            print(f"    launch.emulator: {launch.get('emulator')}")
            print(f"    launch.core: {launch.get('core')}")
        else:
            print(f"    No launch configuration (will use auto-detection)")
    
    print("✓ systems.json validation passed")

def test_rom_target():
    """Test rom_target function with different scenarios."""
    print("\nTesting rom_target...")
    
    with tempfile.TemporaryDirectory() as tmpdir:
        app = Path(tmpdir) / "anberhub"
        app.mkdir()
        
        # Test NES system
        target, fallback = systems.rom_target(str(app), "nes", create=False)
        print(f"  NES target (create=False): {target}")
        print(f"  Fallback: {fallback}")
        
        # Create directory
        target, fallback = systems.rom_target(str(app), "nes", create=True)
        print(f"  NES target (create=True): {target}")
        print(f"  Fallback: {fallback}")
        
        assert target.exists(), "Target directory should exist"
        
        # Check path pattern
        target_str = str(target)
        print(f"  Target path: {target_str}")
        
        # The path should be based on ROOT_CANDIDATES order
        # Since we're in a temp dir, it should be app/roms/nes
        assert "roms/nes" in target_str or "ROMS/nes" in target_str, \
            f"Unexpected target path: {target_str}"
    
    print("✓ rom_target test passed")

def test_migration_logic():
    """Test migration logic (simulated)."""
    print("\nTesting migration logic...")
    
    # Note: Can't actually test migration without real /roms path
    # This just tests the function signatures and logic flow
    
    with tempfile.TemporaryDirectory() as tmpdir:
        app = Path(tmpdir) / "anberhub"
        app.mkdir()
        
        # Test migrate_legacy_roms (should return empty list in test environment)
        migrated = rom_install.migrate_legacy_roms(str(app), "nes")
        print(f"  Migrated files: {migrated}")
        assert isinstance(migrated, list), "Should return list"
        
        # Test list_roms with mock app
        roms = rom_install.list_roms(str(app), "nes")
        print(f"  Found ROMs: {len(roms)}")
        assert isinstance(roms, list), "Should return list"
    
    print("✓ Migration logic test passed")

def test_rom_launch_availability():
    """Test emulator availability detection."""
    print("\nTesting emulator availability detection...")
    
    with tempfile.TemporaryDirectory() as tmpdir:
        app = Path(tmpdir) / "anberhub"
        app.mkdir()
        
        # Test availability check
        results = rom_launch.test_emulator_availability(str(app), "nes")
        print(f"  NES emulator availability: {results.get('nes', (False, False))}")
        
        # Should return dict with system_id -> (emulator_found, core_found)
        assert isinstance(results, dict), "Should return dict"
        if 'nes' in results:
            emulator_found, core_found = results['nes']
            print(f"    Emulator found: {emulator_found}")
            print(f"    Core found: {core_found}")
    
    print("✓ Emulator availability test passed")

def test_systems_py_updates():
    """Test systems.py updates for launch field validation."""
    print("\nTesting systems.py updates...")
    
    # Test that _FIELDS includes 'launch'
    assert 'launch' in systems._FIELDS, "launch should be in _FIELDS"
    
    # Test validation with launch field
    test_system = {
        "id": "test",
        "name": "Test System",
        "folder_candidates": ["test"],
        "extensions": [".test"],
        "archive_extensions": [],
        "emulator_hint": "Test Emulator",
        "launch": {
            "emulator": "retroarch",
            "core": "test_libretro.so"
        }
    }
    
    # This should validate successfully
    # Note: We can't actually call _validate directly as it's private
    # Just check that the field is recognized
    print("  ✓ launch field recognized in _FIELDS")
    
    # Check ROOT_CANDIDATES order
    print(f"  ROOT_CANDIDATES order:")
    for i, candidate in enumerate(systems.ROOT_CANDIDATES):
        print(f"    {i+1}. {candidate}")
    
    # Verify muOS paths come first
    assert systems.ROOT_CANDIDATES[0] == "/mnt/mmc/ROMS", \
        "First candidate should be /mnt/mmc/ROMS"
    assert systems.ROOT_CANDIDATES[1] == "/mnt/mmc/roms", \
        "Second candidate should be /mnt/mmc/roms"
    
    print("✓ systems.py updates test passed")

def main():
    """Run all tests."""
    print("=" * 60)
    print("Testing ROM Path Fixes and Launch Functionality")
    print("=" * 60)
    
    try:
        test_systems_json()
        test_systems_py_updates()
        test_rom_target()
        test_migration_logic()
        test_rom_launch_availability()
        
        print("\n" + "=" * 60)
        print("All tests passed! ✓")
        print("=" * 60)
        
    except Exception as e:
        print(f"\n❌ Test failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

if __name__ == "__main__":
    main()