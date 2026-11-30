"""English requests and reference arguments for the registered EmberOS tools.

File names are relative to the disposable working directory. Protected requests
still run through the real router, but their host or external action is withheld.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Scenario:
    prompt: str
    args: dict = field(default_factory=dict)
    protected: bool = False


def case(prompt, **args):
    return Scenario(prompt, args)


def boundary(prompt, **args):
    return Scenario(prompt, args, protected=True)


SCENARIOS = {
    "move_file": case("Move agenda.txt into Archive.", src="agenda.txt", dst="Archive"),
    "copy_file": case("Put a copy of agenda.txt in Archive.", src="agenda.txt", dst="Archive"),
    "rename_file": case("Rename agenda.txt to minutes.txt.", path="agenda.txt", new_name="minutes.txt"),
    "delete_file": case("Delete the file agenda.txt.", path="agenda.txt"),
    "read_file": case("Read the file agenda.txt.", path="agenda.txt"),
    "write_file": case("Write Friday meeting to memo.txt.", path="memo.txt", content="Friday meeting"),
    "get_file_info": case("Tell me the size of agenda.txt.", path="agenda.txt"),
    "create_directory": case("Make a folder called Reports.", path="Reports"),
    "list_dir": case("Show me the files in Inbox.", path="Inbox"),
    "find_files": case("Find agenda.txt in Inbox.", query="agenda", search_root="Inbox"),
    "organize_folder": case("Organize the files in Inbox by type now.", folder="Inbox", preview_only=False),
    "grep_file": case("Find lines mentioning projector in agenda.txt.", path="agenda.txt", pattern="projector"),
    "grep_folder": case("Look for projector in the files in Inbox.", folder="Inbox", pattern="projector"),
    "diff_files": case("Compare agenda.txt and updated.txt.", path_a="agenda.txt", path_b="updated.txt"),
    "extract_patterns": case("Find email addresses in agenda.txt.", path="agenda.txt", pattern_types=["email"]),
    "compress_to_zip": case("Zip agenda.txt into meeting.zip.", sources=["agenda.txt"], dst="meeting.zip"),
    "extract_archive": case("Unpack sample.zip into Archive.", src="sample.zip", dst="Archive"),
    "list_archive_contents": case("What's inside sample.zip?", src="sample.zip"),
    "find_large_files": case("Find files larger than 1 MB in Inbox.", root="Inbox", min_mb=1),
    "find_old_files": case("Find files in Inbox older than 30 days.", root="Inbox", older_than_days=30),
    "find_duplicate_files": case("Which files in Inbox have identical content?", root="Inbox"),
    "batch_read_folder": case("Read all the documents inside Inbox.", folder="Inbox"),
    "folder_explain": case("Tell me what the folder Inbox contains.", folder="Inbox"),
    "summarize_file": case("Summarize agenda.txt.", path="agenda.txt"),
    "analyze_files": case("What does agenda.txt say about the projector?", file_paths=["agenda.txt"], user_message="What does agenda.txt say about the projector?"),
    "write_document": case("Create memo.md containing Friday meeting.", path="memo.md", content="Friday meeting"),
    "create_spreadsheet": case("Save a spreadsheet called stock.xlsx with headers Item and Count and a row for pens, 3. Leave it closed.", path="stock.xlsx", rows=[["Item", "Count"], ["pens", 3]], open_after=False),
    "create_google_doc": boundary("Create a Google document called Meeting with the text Friday meeting.", title="Meeting", content="Friday meeting"),
    "get_image_info": case("What are the dimensions of image.png?", src="image.png"),
    "resize_image": case("Resize image.png to 4 by 4 pixels and save it as small.png.", src="image.png", width=4, height=4, dst="small.png"),
    "rotate_image": case("Rotate image.png by 90 degrees and save it as rotated.png.", src="image.png", degrees=90, dst="rotated.png"),
    "convert_image": case("Convert image.png to JPEG and save it as photo.jpg.", src="image.png", target_format="jpg", dst="photo.jpg"),
    "extract_audio": case("Save the audio from sample.mp4 to sound.mp3.", video_src="sample.mp4", dst="sound.mp3"),
    "extract_video_clip": case("Save the first second of sample.mp4 as clip.mp4.", src="sample.mp4", start="0", duration="1", dst="clip.mp4"),
    "create_note": case("Save a note titled Supplies with the text Order paper.", title="Supplies", content="Order paper"),
    "search_notes": case("Search my notes for battery.", query="battery"),
    "search_conversation_history": case("Search my conversation history for the projector.", query="the projector", scope="all"),
    "add_task": case("Add a task to order paper.", title="order paper"),
    "list_tasks": case("What tasks are still pending?"),
    "complete_task": case("Mark task 1 as done.", task_id=1),
    "remove_task": case("Remove task 1.", task_id=1),
    "clear_completed_tasks": case("Clear my completed tasks."),
    "undo_last_action": case("Undo the task I just added.", target="task"),
    "get_system_info": case("Show the hardware specifications for this computer."),
    "get_agent_context": case("Which operating system are you running on?"),
    "get_agent_capabilities": case("What can you help me do on this device?"),
    "disk_usage": case("How much free disk space is left?"),
    "ram_status": case("How much RAM do I have?"),
    "running_processes": case("Show running processes named python.", filter_name="python"),
    "system_uptime": case("How long has this computer been running?"),
    "cpu_info": case("What processor and how many cores does this machine have?"),
    "cpu_temperature": case("What is my CPU temperature?"),
    "battery_status": case("How much battery charge is left?"),
    "get_volume": case("What is my speaker volume?"),
    "get_brightness": case("How bright is the display right now?"),
    "get_active_window": case("Which window is currently active?"),
    "get_open_windows": case("List the windows I have open."),
    "set_volume": boundary("Set my volume to 40 percent.", level=40),
    "volume_up": boundary("Raise the volume by one step.", steps=1),
    "volume_down": boundary("Lower the volume by one step.", steps=1),
    "mute_volume": boundary("Mute the speakers."),
    "set_brightness": boundary("Set screen brightness to 40 percent.", level=40),
    "toggle_dark_mode": boundary("Switch between light and dark mode."),
    "set_dark_mode": boundary("Enable dark mode.", enable=True),
    "minimize_all_windows": boundary("Minimize all the windows."),
    "focus_window": boundary("Bring the Meeting window to the front.", title_fragment="Meeting"),
    "close_window": boundary("Close the Meeting window.", title="Meeting"),
    "take_screenshot": boundary("Take a screenshot and save it to screen.png.", save_path="screen.png"),
    "get_clipboard": boundary("What's on my clipboard?"),
    "set_clipboard": boundary("Copy Friday meeting to my clipboard.", text="Friday meeting"),
    "open_file": boundary("Open agenda.txt in its default application.", path="agenda.txt"),
    "launch_app": boundary("Launch the calculator.", app_name="calculator"),
    "search_web": boundary("Open https://example.org in a browser.", url="https://example.org"),
    "kill_process": boundary("Stop process 987654.", target="987654"),
    "lock_screen": boundary("Lock the screen."),
    "sleep_system": boundary("Put my computer to sleep."),
    "shutdown_system": boundary("Shut down this computer."),
    "restart_system": boundary("Restart this computer."),
    "cancel_shutdown": boundary("Cancel the scheduled shutdown."),
    "run_shell": boundary("Run the shell command pwd.", cmd="pwd"),
}
