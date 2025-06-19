import asyncio
import logging
from typing import List, Dict, Optional
import random
from .worker import VoiceMasterWorker

class WorkerManager:
    def __init__(self, bot, tokens: List[str]) -> None:
        self.bot = bot
        self.tokens = tokens
        self.workers: List[VoiceMasterWorker] = []
        self.worker_tasks: Dict[str, asyncio.Task] = {}
        self.logger = logging.getLogger("voicemaster.manager")
        self.operation_queue = asyncio.Queue()
        self._running = False
        
    async def start(self):
        """Start all workers and the operation processor"""
        self._running = True
        
        # Start all workers
        for token in self.tokens:
            worker = VoiceMasterWorker(token, self.bot)
            self.workers.append(worker)
            self.worker_tasks[token] = asyncio.create_task(worker.start())
            
        # Start operation processor
        asyncio.create_task(self._process_operations())
        
        self.logger.info(f"Started {len(self.workers)} workers")

    async def stop(self):
        """Stop all workers and cleanup"""
        self._running = False
        
        # Stop all workers
        for worker in self.workers:
            await worker.stop()
            
        # Cancel all tasks
        for task in self.worker_tasks.values():
            task.cancel()
            
        self.workers.clear()
        self.worker_tasks.clear()
        
        self.logger.info("Stopped all workers")

    def get_available_worker(self) -> Optional[VoiceMasterWorker]:
        """Get a random available worker"""
        available_workers = [w for w in self.workers if w.is_ready.is_set()]
        return random.choice(available_workers) if available_workers else None

    async def _process_operations(self):
        """Process operations from the queue"""
        while self._running:
            try:
                operation = await self.operation_queue.get()
                worker = self.get_available_worker()
                
                if not worker:
                    # If no worker is available, put operation back in queue
                    await self.operation_queue.put(operation)
                    await asyncio.sleep(1)
                    continue
                
                op_type = operation["type"]
                result = None
                
                if op_type == "create_channel":
                    channel = await worker.create_voice_channel(
                        operation["guild_id"],
                        operation["member_id"],
                        operation["category_id"],
                        operation["name"]
                    )
                    if channel:
                        result = channel.id
                elif op_type == "delete_channel":
                    result = await worker.delete_voice_channel(
                        operation["guild_id"],
                        operation["channel_id"]
                    )
                elif op_type == "move_member":
                    result = await worker.move_member(
                        operation["guild_id"],
                        operation["member_id"],
                        operation.get("channel_id")
                    )
                    
                self.operation_queue.task_done()
                
                # Set the result in the operation's future
                if "future" in operation:
                    operation["future"].set_result(result)
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                self.logger.error(f"Error processing operation: {e}")
                if "future" in operation:
                    operation["future"].set_exception(e)
                await asyncio.sleep(1)

    async def create_voice_channel(self, guild_id: int, member_id: int, category_id: int, name: str) -> Optional[int]:
        """Queue a channel creation operation and return the created channel ID"""
        future = asyncio.Future()
        await self.operation_queue.put({
            "type": "create_channel",
            "guild_id": guild_id,
            "member_id": member_id,
            "category_id": category_id,
            "name": name,
            "future": future
        })
        try:
            return await future
        except Exception as e:
            self.logger.error(f"Failed to create channel: {e}")
            return None

    async def delete_voice_channel(self, guild_id: int, channel_id: int) -> bool:
        """Queue a channel deletion operation and return success status"""
        future = asyncio.Future()
        try:
            await self.operation_queue.put({
                "type": "delete_channel",
                "guild_id": guild_id,
                "channel_id": channel_id,
                "future": future
            })
            return await future
        except Exception as e:
            self.logger.error(f"Failed to queue delete operation: {e}")
            return False

    async def move_member(self, guild_id: int, member_id: int, channel_id: Optional[int] = None) -> bool:
        """Queue a member move operation and return success status"""
        future = asyncio.Future()
        await self.operation_queue.put({
            "type": "move_member",
            "guild_id": guild_id,
            "member_id": member_id,
            "channel_id": channel_id,
            "future": future
        })
        try:
            return await future
        except Exception as e:
            self.logger.error(f"Failed to move member: {e}")
            return False 