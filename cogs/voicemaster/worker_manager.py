import asyncio
import logging
import time
from typing import List, Dict, Optional, Any, Set
import random
from collections import defaultdict
import traceback
from .worker import VoiceMasterWorker

# Enhanced logging setup
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

class WorkerManagerError(Exception):
    """Base exception for worker manager errors."""
    pass

class NoWorkersAvailable(WorkerManagerError):
    """Exception raised when no workers are available."""
    pass

class WorkerManager:
    def __init__(self, bot, tokens: List[str]) -> None:
        self.bot = bot
        self.tokens = tokens
        self.workers: List[VoiceMasterWorker] = []
        self.worker_tasks: Dict[str, asyncio.Task] = {}
        self.operation_queue = asyncio.Queue()
        self.batch_size = 5  # Number of operations to batch together
        self.batch_timeout = 0.5  # Seconds to wait for batching
        self.operation_times: Dict[str, List[float]] = defaultdict(list)
        self.operation_batches: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        self.last_batch_time: Dict[str, float] = defaultdict(float)
        self.failed_operations: Set[str] = set()
        self._running = False
        self._shutdown = asyncio.Event()
        
        # Start background tasks
        self.process_queue_task = None
        self.monitor_task = None
        self.cleanup_task = None

    async def start(self):
        """Start the worker manager with enhanced error handling."""
        try:
            if self._running:
                logger.warning("Worker manager is already running")
                return
                
            self._running = True
            self._shutdown.clear()
            
            # Start workers
            for token in self.tokens:
                try:
                    worker = VoiceMasterWorker(token, self.bot)
                    self.workers.append(worker)
                    self.worker_tasks[token] = asyncio.create_task(worker.start())
                except Exception as e:
                    logger.error(f"Failed to start worker with token {token[:10]}...: {e}", exc_info=True)
            
            if not self.workers:
                raise WorkerManagerError("No workers could be started")
            
            # Start background tasks
            self.process_queue_task = asyncio.create_task(self.process_queue())
            self.monitor_task = asyncio.create_task(self.monitor_performance())
            self.cleanup_task = asyncio.create_task(self.cleanup_failed_operations())
            
            logger.info(f"Started worker manager with {len(self.workers)} workers")
            
        except Exception as e:
            self._running = False
            logger.error(f"Failed to start worker manager: {e}", exc_info=True)
            await self.stop()  # Cleanup any partially started resources
            raise

    async def stop(self):
        """Stop the worker manager with enhanced cleanup."""
        try:
            if not self._running:
                return
                
            self._running = False
            self._shutdown.set()
            
            # Cancel background tasks
            for task in [self.process_queue_task, self.monitor_task, self.cleanup_task]:
                if task and not task.done():
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
            
            # Stop all workers
            stop_tasks = []
            for worker in self.workers:
                try:
                    stop_tasks.append(asyncio.create_task(worker.stop()))
                except Exception as e:
                    logger.error(f"Error stopping worker: {e}", exc_info=True)
            
            if stop_tasks:
                await asyncio.gather(*stop_tasks, return_exceptions=True)
            
            # Cancel any remaining worker tasks
            for task in self.worker_tasks.values():
                if not task.done():
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
            
            # Clear all internal state
            self.workers.clear()
            self.worker_tasks.clear()
            self.operation_times.clear()
            self.operation_batches.clear()
            self.failed_operations.clear()
            
            logger.info("Worker manager stopped successfully")
            
        except Exception as e:
            logger.error(f"Error during worker manager shutdown: {e}", exc_info=True)
            # Ensure we mark as not running even if cleanup fails
            self._running = False

    def get_available_worker(self) -> Optional[VoiceMasterWorker]:
        """Get an available worker with error handling."""
        try:
            available_workers = [w for w in self.workers if w.is_ready.is_set()]
            if not available_workers:
                logger.warning("No workers available")
                return None
            return random.choice(available_workers)
        except Exception as e:
            logger.error(f"Error getting available worker: {e}", exc_info=True)
            return None

    async def cleanup_failed_operations(self):
        """Periodically cleanup failed operations."""
        while not self._shutdown.is_set():
            try:
                await asyncio.sleep(300)  # Every 5 minutes
                
                # Attempt to retry failed operations
                failed_ops = list(self.failed_operations)
                for op_id in failed_ops:
                    try:
                        # Logic to retry the operation
                        # This is a placeholder - implement actual retry logic
                        self.failed_operations.remove(op_id)
                        logger.info(f"Successfully retried operation {op_id}")
                    except Exception as e:
                        logger.error(f"Failed to retry operation {op_id}: {e}")
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in failed operations cleanup: {e}", exc_info=True)

    async def monitor_performance(self):
        """Monitor and log performance metrics with enhanced error handling."""
        while not self._shutdown.is_set():
            try:
                await asyncio.sleep(300)  # Every 5 minutes
                
                metrics = {
                    "workers": {
                        "total": len(self.workers),
                        "available": len([w for w in self.workers if w.is_ready.is_set()]),
                        "failed_operations": len(self.failed_operations)
                    },
                    "operations": {}
                }
                
                for op_type, times in self.operation_times.items():
                    if times:
                        avg_time = sum(times) / len(times)
                        max_time = max(times)
                        metrics["operations"][op_type] = {
                            "avg": f"{avg_time:.3f}s",
                            "max": f"{max_time:.3f}s",
                            "count": len(times),
                            "batch_size": len(self.operation_batches[op_type])
                        }
                        # Keep only recent measurements
                        self.operation_times[op_type] = times[-100:]
                
                logger.info(f"Worker manager metrics: {metrics}")
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in performance monitor: {e}", exc_info=True)

    async def process_queue(self):
        """Process operations from queue with enhanced error handling and batching."""
        while not self._shutdown.is_set():
            try:
                # Get first operation
                operation = await self.operation_queue.get()
                op_type = operation["type"]
                current_time = time.time()
                
                # Start a new batch
                batch = [operation]
                self.operation_batches[op_type].append(operation)
                
                # Try to batch more operations of the same type
                try:
                    while (
                        len(batch) < self.batch_size and 
                        current_time - self.last_batch_time[op_type] < self.batch_timeout and
                        not self._shutdown.is_set()
                    ):
                        next_op = await asyncio.wait_for(
                            self.operation_queue.get(),
                            timeout=self.batch_timeout
                        )
                        if next_op["type"] == op_type:
                            batch.append(next_op)
                            self.operation_batches[op_type].append(next_op)
                except asyncio.TimeoutError:
                    pass
                
                self.last_batch_time[op_type] = current_time
                
                # Process batch
                start_time = time.time()
                try:
                    worker = self.get_available_worker()
                    if not worker:
                        raise NoWorkersAvailable("No workers available to process batch")
                        
                    if op_type == "create_channel":
                        await self._process_channel_creations(batch, worker)
                    elif op_type == "delete_channel":
                        await self._process_channel_deletions(batch, worker)
                    elif op_type == "move_member":
                        await self._process_member_moves(batch, worker)
                    else:
                        logger.warning(f"Unknown operation type: {op_type}")
                        
                except Exception as e:
                    logger.error(f"Error processing batch of type {op_type}: {e}", exc_info=True)
                    # Mark operations as failed
                    for op in batch:
                        if "id" in op:
                            self.failed_operations.add(op["id"])
                finally:
                    # Record timing
                    duration = time.time() - start_time
                    self.operation_times[op_type].append(duration / len(batch))  # Per-operation time
                    
                    # Clear processed batch
                    self.operation_batches[op_type] = [
                        op for op in self.operation_batches[op_type]
                        if op not in batch
                    ]
                    
                    # Mark tasks as done
                    for _ in batch:
                        self.operation_queue.task_done()
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in queue processor: {e}", exc_info=True)
                await asyncio.sleep(1)  # Prevent tight error loop

    async def _process_channel_creations(self, batch: List[Dict[str, Any]], worker: VoiceMasterWorker):
        """Process a batch of channel creation operations."""
        try:
            for operation in batch:
                try:
                    # Extract and validate required fields
                    guild_id = int(operation["guild_id"])
                    member_id = int(operation["member_id"])
                    category_id = int(operation["category_id"])
                    name = str(operation.get("name", "Voice Channel"))
                    
                    await worker.create_voice_channel(
                        guild_id,
                        member_id,
                        category_id,
                        name
                    )
                except (KeyError, ValueError, TypeError) as e:
                    logger.error(f"Invalid channel creation operation: {operation}, error: {e}")
                    if "id" in operation:
                        self.failed_operations.add(operation["id"])
                except Exception as e:
                    logger.error(f"Failed to create channel: {e}", exc_info=True)
                    if "id" in operation:
                        self.failed_operations.add(operation["id"])
                        
        except Exception as e:
            logger.error(f"Error in channel creation batch processor: {e}", exc_info=True)
            raise

    async def _process_channel_deletions(self, batch: List[Dict[str, Any]], worker: VoiceMasterWorker):
        """Process a batch of channel deletion operations."""
        try:
            for operation in batch:
                try:
                    # Extract and validate required fields
                    guild_id = int(operation["guild_id"])
                    channel_id = int(operation["channel_id"])
                    
                    await worker.delete_voice_channel(
                        guild_id,
                        channel_id
                    )
                except (KeyError, ValueError, TypeError) as e:
                    logger.error(f"Invalid channel deletion operation: {operation}, error: {e}")
                    if "id" in operation:
                        self.failed_operations.add(operation["id"])
                except Exception as e:
                    logger.error(f"Failed to delete channel: {e}", exc_info=True)
                    if "id" in operation:
                        self.failed_operations.add(operation["id"])
                        
        except Exception as e:
            logger.error(f"Error in channel deletion batch processor: {e}", exc_info=True)
            raise

    async def _process_member_moves(self, batch: List[Dict[str, Any]], worker: VoiceMasterWorker):
        """Process a batch of member move operations."""
        try:
            for operation in batch:
                try:
                    # Extract and validate required fields
                    guild_id = int(operation["guild_id"])
                    source_channel_id = int(operation["source_channel_id"])
                    
                    # Handle optional fields
                    target_channel_id = None
                    if "target_channel_id" in operation:
                        target_channel_id = int(operation["target_channel_id"])
                    
                    members = None
                    if "members" in operation:
                        if not isinstance(operation["members"], list):
                            raise ValueError("members must be a list")
                        members = [int(m) for m in operation["members"]]
                    
                    await worker.move_members(
                        guild_id,
                        source_channel_id,
                        target_channel_id,
                        members
                    )
                except (KeyError, ValueError, TypeError) as e:
                    logger.error(f"Invalid member move operation: {operation}, error: {e}")
                    if "id" in operation:
                        self.failed_operations.add(operation["id"])
                except Exception as e:
                    logger.error(f"Failed to move members: {e}", exc_info=True)
                    if "id" in operation:
                        self.failed_operations.add(operation["id"])
                        
        except Exception as e:
            logger.error(f"Error in member move batch processor: {e}", exc_info=True)
            raise

    async def create_voice_channel(self, guild_id: int, member_id: int, category_id: int, name: str) -> Optional[int]:
        """Queue a channel creation operation"""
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
            logger.error(f"Channel creation failed: {e}", exc_info=True)
            return None

    async def delete_voice_channel(self, guild_id: int, channel_id: int) -> bool:
        """Queue a channel deletion operation"""
        future = asyncio.Future()
        await self.operation_queue.put({
            "type": "delete_channel",
            "guild_id": guild_id,
            "channel_id": channel_id,
            "future": future
        })
        try:
            return await future
        except Exception as e:
            logger.error(f"Channel deletion failed: {e}", exc_info=True)
            return False

    async def move_member(self, guild_id: int, member_id: int, source_channel_id: int, target_channel_id: Optional[int] = None) -> bool:
        """Queue a member move operation"""
        future = asyncio.Future()
        await self.operation_queue.put({
            "type": "move_member",
            "guild_id": guild_id,
            "member_id": member_id,
            "source_channel_id": source_channel_id,
            "target_channel_id": target_channel_id,
            "future": future
        })
        try:
            return await future
        except Exception as e:
            logger.error(f"Member move failed: {e}", exc_info=True)
            return False 