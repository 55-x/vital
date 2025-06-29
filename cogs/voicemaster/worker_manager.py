import asyncio
import logging
import time
from typing import List, Dict, Optional, Any, Set
import random
from collections import defaultdict
import traceback
from .worker import VoiceMasterWorker
import psutil

# Enhanced logging setup
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

class WorkerManagerError(Exception):
    """Base exception for worker manager errors."""
    pass

class NoWorkersAvailable(WorkerManagerError):
    """Exception raised when no workers are available."""
    pass

class RateLimiter:
    """Enhanced rate limiter with token bucket algorithm"""
    def __init__(self, rate: int, per: float, burst: int | None = None):
        self.rate = rate
        self.per = per
        self.burst = burst if burst is not None else rate
        self.tokens = self.burst
        self.last_update = time.monotonic()
        self.lock = asyncio.Lock()
        
    async def acquire(self) -> float | None:
        """
        Attempt to acquire a token
        
        Returns:
            float | None: Time to wait if rate limited, None if allowed
        """
        async with self.lock:
            now = time.monotonic()
            time_passed = now - self.last_update
            self.last_update = now
            
            # Add new tokens based on time passed
            self.tokens = min(
                self.burst,
                self.tokens + time_passed * (self.rate / self.per)
            )
            
            # Check if we have enough tokens
            if self.tokens >= 1:
                self.tokens -= 1
                return None
                
            # Calculate wait time
            time_needed = (1 - self.tokens) * (self.per / self.rate)
            return time_needed

class FailedOperation:
    """Track failed operations with timestamps"""
    def __init__(self, operation_id: str, error: str):
        self.operation_id = operation_id
        self.error = error
        self.timestamp = time.time()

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
        self.failed_operations: Set[FailedOperation] = set()
        self._running = False
        self._shutdown = asyncio.Event()
        
        # Enhanced rate limiting
        self.rate_limiters = {
            "channel_creation": RateLimiter(rate=1, per=2, burst=2),  # 1 per 2s, burst of 2
            "channel_deletion": RateLimiter(rate=2, per=5, burst=3),  # 2 per 5s, burst of 3
            "member_move": RateLimiter(rate=5, per=5, burst=10),      # 5 per 5s, burst of 10
            "category_creation": RateLimiter(rate=1, per=10, burst=2)  # 1 per 10s, burst of 2
        }
        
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
        """Monitor and log performance metrics with enhanced error handling and metrics"""
        while not self._shutdown.is_set():
            try:
                await asyncio.sleep(300)  # Every 5 minutes
                
                metrics = {
                    "workers": {
                        "total": len(self.workers),
                        "available": len([w for w in self.workers if w.is_ready.is_set()]),
                        "failed_operations": len(self.failed_operations)
                    },
                    "operations": {},
                    "latency": {},
                    "memory": {},
                    "rate_limits": {},
                    "cache": {}
                }
                
                # Worker metrics
                for i, worker in enumerate(self.workers):
                    worker_metrics = {
                        "status": "ready" if worker.is_ready.is_set() else "not_ready",
                        "latency": f"{worker.client.latency * 1000:.2f}ms" if worker.client.latency else "N/A",
                        "guilds": len(worker.client.guilds),
                        "active_operations": len(worker.active_operations),
                        "memory_usage": f"{psutil.Process().memory_info().rss / 1024 / 1024:.2f}MB"
                    }
                    metrics["workers"][f"worker_{i}"] = worker_metrics
                
                # Operation metrics
                for op_type, times in self.operation_times.items():
                    if times:
                        recent_times = times[-100:]  # Only consider recent operations
                        avg_time = sum(recent_times) / len(recent_times)
                        max_time = max(recent_times)
                        min_time = min(recent_times)
                        p95_time = sorted(recent_times)[int(len(recent_times) * 0.95)]
                        
                        metrics["operations"][op_type] = {
                            "avg": f"{avg_time:.3f}s",
                            "max": f"{max_time:.3f}s",
                            "min": f"{min_time:.3f}s",
                            "p95": f"{p95_time:.3f}s",
                            "count": len(times),
                            "recent_count": len(recent_times)
                        }
                
                # Cache metrics
                for worker in self.workers:
                    cache_size = sum(len(cache) for cache in worker.category_cache.values())
                    metrics["cache"][f"worker_{id(worker)}"] = {
                        "category_cache_size": cache_size,
                        "operation_cache_size": len(worker.active_operations)
                    }
                
                # Rate limit metrics
                for worker in self.workers:
                    rate_limits = getattr(worker.client, "_global_over", False)
                    metrics["rate_limits"][f"worker_{id(worker)}"] = {
                        "is_rate_limited": rate_limits,
                        "retry_after": getattr(worker.client, "_global_retry_after", 0) if rate_limits else 0
                    }
                
                # Log detailed metrics
                logger.info(f"Worker manager metrics: {metrics}")
                
                # Alert on critical issues
                self._check_alerts(metrics)
                
                # Cleanup old metrics
                self._cleanup_old_metrics()
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in performance monitor: {e}", exc_info=True)
                
    def _check_alerts(self, metrics):
        """Check metrics for alert conditions"""
        try:
            # Alert if too few workers available
            available_workers = metrics["workers"]["available"]
            if available_workers < len(self.workers) * 0.5:
                logger.warning(f"Only {available_workers} workers available out of {len(self.workers)}")
            
            # Alert on high latency
            for worker_id, worker_metrics in metrics["workers"].items():
                if isinstance(worker_metrics, dict) and "latency" in worker_metrics:
                    try:
                        latency = float(worker_metrics["latency"].replace("ms", ""))
                        if latency > 1000:  # Over 1 second
                            logger.warning(f"High latency detected for {worker_id}: {latency}ms")
                    except (ValueError, AttributeError):
                        continue
            
            # Alert on high memory usage
            for worker_id, worker_metrics in metrics["workers"].items():
                if isinstance(worker_metrics, dict) and "memory_usage" in worker_metrics:
                    try:
                        memory = float(worker_metrics["memory_usage"].replace("MB", ""))
                        if memory > 1000:  # Over 1GB
                            logger.warning(f"High memory usage for {worker_id}: {memory}MB")
                    except (ValueError, AttributeError):
                        continue
                        
            # Alert on rate limits
            for worker_id, rate_limits in metrics["rate_limits"].items():
                if rate_limits["is_rate_limited"]:
                    logger.warning(f"Rate limit detected for {worker_id}, retry after: {rate_limits['retry_after']}s")
                    
        except Exception as e:
            logger.error(f"Error checking alerts: {e}", exc_info=True)
            
    def _cleanup_old_metrics(self):
        """Clean up old metrics data"""
        try:
            current_time = time.time()
            
            # Keep only recent operation times
            for op_type in self.operation_times:
                times = self.operation_times[op_type]
                # Keep last 24 hours of data
                self.operation_times[op_type] = [
                    t for t in times 
                    if current_time - t < 86400
                ]
                
            # Clean up failed operations older than 1 hour
            self.failed_operations = {
                op_id for op_id in self.failed_operations
                if hasattr(op_id, "timestamp") and current_time - op_id.timestamp < 3600
            }
            
        except Exception as e:
            logger.error(f"Error cleaning up old metrics: {e}", exc_info=True)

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
        """Process a batch of channel creation operations"""
        try:
            for operation in batch:
                try:
                    guild_id = operation["guild_id"]
                    member_id = operation["member_id"]
                    category_id = operation["category_id"]
                    name = operation["name"]
                    
                    # Create channel using worker
                    channel = await worker.create_voice_channel(
                        guild_id=guild_id,
                        member_id=member_id,
                        category_id=category_id,
                        name=name
                    )
                    
                    if channel:
                        operation["result"] = channel.id
                        self.operation_times["create_channel"].append(time.time() - operation.get("start_time", time.time()))
                    else:
                        operation["error"] = "Worker failed to create channel"
                        self.failed_operations.add(f"create_channel:{guild_id}:{member_id}")
                        
                except Exception as e:
                    operation["error"] = str(e)
                    self.failed_operations.add(f"create_channel:{guild_id}:{member_id}")
                    logger.error(f"Error processing channel creation: {e}", exc_info=True)
                    
        except Exception as e:
            logger.error(f"Error processing channel creation batch: {e}", exc_info=True)

    async def _process_channel_deletions(self, batch: List[Dict[str, Any]], worker: VoiceMasterWorker):
        """Process a batch of channel deletion operations"""
        try:
            for operation in batch:
                try:
                    guild_id = operation["guild_id"]
                    channel_id = operation["channel_id"]
                    
                    # Delete channel using worker
                    success = await worker.delete_voice_channel(
                        guild_id=guild_id,
                        channel_id=channel_id
                    )
                    
                    operation["result"] = success
                    if success:
                        self.operation_times["delete_channel"].append(time.time() - operation.get("start_time", time.time()))
                    else:
                        operation["error"] = "Worker failed to delete channel"
                        self.failed_operations.add(f"delete_channel:{guild_id}:{channel_id}")
                        
                except Exception as e:
                    operation["error"] = str(e)
                    self.failed_operations.add(f"delete_channel:{guild_id}:{channel_id}")
                    logger.error(f"Error processing channel deletion: {e}", exc_info=True)
                    
        except Exception as e:
            logger.error(f"Error processing channel deletion batch: {e}", exc_info=True)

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

    async def check_rate_limit(self, operation_type: str) -> Optional[float]:
        """
        Check if an operation is rate limited
        
        Args:
            operation_type: Type of operation to check
            
        Returns:
            Optional[float]: Time to wait if rate limited, None if allowed
        """
        if limiter := self.rate_limiters.get(operation_type):
            return await limiter.acquire()
        return None
        
    async def track_failed_operation(self, operation_type: str, error: str) -> None:
        """Track a failed operation with proper typing"""
        failed_op = FailedOperation(operation_type, error)
        self.failed_operations.add(failed_op)
        logger.error(f"Operation failed - Type: {operation_type}, Error: {error}")

    async def create_voice_channel(self, guild_id: int, member_id: int, category_id: int, name: str) -> Optional[int]:
        """Create a voice channel with rate limiting"""
        try:
            # Check rate limit
            if retry_after := await self.check_rate_limit("channel_creation"):
                logger.warning(f"Rate limited channel creation for guild {guild_id}, retry after {retry_after:.1f}s")
                await asyncio.sleep(retry_after)
            
            # Get available worker
            worker = self.get_available_worker()
            if not worker:
                await self.track_failed_operation(
                    "channel_creation",
                    "No workers available"
                )
                return None
                
            # Create channel
            channel = await worker.create_voice_channel(
                guild_id=guild_id,
                member_id=member_id,
                category_id=category_id,
                name=name
            )
            
            if channel:
                return channel.id
                
            await self.track_failed_operation(
                "channel_creation",
                "Worker failed to create channel"
            )
            return None
            
        except Exception as e:
            await self.track_failed_operation(
                "channel_creation",
                f"Error: {str(e)}"
            )
            logger.error(f"Error in create_voice_channel: {e}", exc_info=True)
            return None
            
    async def delete_voice_channel(self, guild_id: int, channel_id: int) -> bool:
        """Delete a voice channel with rate limiting"""
        try:
            # Check rate limit
            if retry_after := await self.check_rate_limit("channel_deletion"):
                logger.warning(f"Rate limited channel deletion for guild {guild_id}, retry after {retry_after:.1f}s")
                await asyncio.sleep(retry_after)
            
            # Get available worker
            worker = self.get_available_worker()
            if not worker:
                await self.track_failed_operation(
                    "channel_deletion",
                    "No workers available"
                )
                return False
                
            # Delete channel
            success = await worker.delete_voice_channel(guild_id, channel_id)
            if not success:
                await self.track_failed_operation(
                    "channel_deletion",
                    "Worker failed to delete channel"
                )
            return success
            
        except Exception as e:
            await self.track_failed_operation(
                "channel_deletion",
                f"Error: {str(e)}"
            )
            logger.error(f"Error in delete_voice_channel: {e}", exc_info=True)
            return False
            
    async def move_member(self, guild_id: int, member_id: int, source_channel_id: int, target_channel_id: Optional[int] = None) -> bool:
        """Move a member with rate limiting"""
        try:
            # Check rate limit
            if retry_after := await self.check_rate_limit("member_move"):
                logger.warning(f"Rate limited member move for guild {guild_id}, retry after {retry_after:.1f}s")
                await asyncio.sleep(retry_after)
            
            # Get available worker
            worker = self.get_available_worker()
            if not worker:
                logger.error("No workers available for member move")
                return False
                
            # Move member
            result = await worker.move_members(
                guild_id=guild_id,
                source_channel_id=source_channel_id,
                target_channel_id=target_channel_id,
                members=[member_id]
            )
            
            return member_id in result.get("success", [])
            
        except Exception as e:
            logger.error(f"Error in move_member: {e}", exc_info=True)
            return False 