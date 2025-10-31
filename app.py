import streamlit as st
import pandas as pd
import logging
import math
import sys
from io import StringIO

# --- Logger Setup ---
# Setup logging to output to console
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout)  # Output logs to stdout
    ]
)

def to_csv(df):
    """Converts a DataFrame to a CSV string for downloading."""
    try:
        return df.to_csv(index=False).encode('utf-8')
    except Exception as e:
        logging.error(f"Failed to convert DataFrame to CSV: {e}", exc_info=True)
        return None

def calculate_stats(df, faculty_columns):
    """
    Calculates the preference statistics for each faculty.
    
    Args:
        df (pd.DataFrame): The *original* input DataFrame.
        faculty_columns (list): List of faculty names.
        
    Returns:
        pd.DataFrame: A DataFrame with stats (e.g., fac_preference_count.csv).
    """
    try:
        n_faculty = len(faculty_columns)
        logging.info(f"Calculating stats for {n_faculty} faculty.")
        
        # Initialize counts
        fac_preference_counts = {
            fac: {rank: 0 for rank in range(1, n_faculty + 1)} 
            for fac in faculty_columns
        }
        
        # Iterate over each student's preferences
        for _, row in df.iterrows():
            for fac in faculty_columns:
                try:
                    # Get the rank this student gave to this faculty
                    rank = int(row[fac])
                    if 1 <= rank <= n_faculty:
                        fac_preference_counts[fac][rank] += 1
                    else:
                        logging.warning(
                            f"Rank {rank} for faculty {fac} (Roll: {row.get('Roll')}) is out of bounds (1-{n_faculty})."
                        )
                except ValueError:
                    logging.warning(
                        f"Invalid rank value '{row[fac]}' for {fac} (Roll: {row.get('Roll')}). Skipping."
                    )
                except Exception as e:
                    logging.error(f"Error processing stats for roll {row.get('Roll')}, fac {fac}: {e}")

        # Convert the dictionary to a DataFrame for output
        df_stats = pd.DataFrame.from_dict(fac_preference_counts, orient='index')
        # Name columns "Count Pref 1", "Count Pref 2", ...
        df_stats.columns = [f"Count Pref {i}" for i in range(1, n_faculty + 1)]
        df_stats.index.name = "Fac"
        df_stats = df_stats.reset_index()
        
        logging.info("Faculty preference stats calculation complete.")
        return df_stats
        
    except Exception as e:
        logging.error(f"Error in calculate_stats: {e}", exc_info=True)
        # Return an empty DataFrame on failure
        return pd.DataFrame(columns=["Fac"] + [f"Count Pref {i}" for i in range(1, len(faculty_columns) + 1)])


def perform_allocation(df):
    """
    Performs the main student-faculty allocation logic.
    
    Args:
        df (pd.DataFrame): The input DataFrame, which will be sorted.
        
    Returns:
        tuple: (df_alloc_final, faculty_load)
               df_alloc_final: DataFrame with final allocations.
               faculty_load: Dict of faculty names to their student counts.
    """
    try:
        logging.info("Starting allocation process...")
        
        # --- 1. Identify Faculty Columns ---
        # Find the "CGPA" column and take all columns after it.
        try:
            cgpa_index = df.columns.get_loc("CGPA")
        except KeyError:
            logging.error("Critical Error: 'CGPA' column not found in input file.")
            st.error("Input file is missing the 'CGPA' column.")
            return None, None
            
        faculty_columns = df.columns[cgpa_index + 1:].tolist()
        n_faculty = len(faculty_columns)
        
        if n_faculty == 0:
            logging.error("Critical Error: No faculty columns found after 'CGPA'.")
            st.error("No faculty preference columns found after 'CGPA'.")
            return None, None
            
        logging.info(f"Found {n_faculty} faculty: {', '.join(faculty_columns)}")

        # --- 2. Sort Students by CGPA ---
        # Ensure CGPA is numeric for correct sorting
        df['CGPA'] = pd.to_numeric(df['CGPA'], errors='coerce')
        # Drop students with invalid CGPA
        df.dropna(subset=['CGPA'], inplace=True)
        
        df_sorted = df.sort_values(by="CGPA", ascending=False)
        students_data = df_sorted.to_dict('records') # List of dicts, sorted by CGPA
        n_students = len(students_data)
        logging.info(f"Sorted {n_students} students by CGPA.")

        # --- 3. Create Student Preference Maps ---
        # Create a map for each student: {roll: {rank: fac_name}}
        # e.g., student_prefs['1601CB01'][1] = 'RM'
        student_prefs = {}
        for student in students_data:
            roll = student['Roll']
            prefs = {}
            for fac in faculty_columns:
                try:
                    rank = int(student[fac])
                    prefs[rank] = fac
                except Exception:
                    logging.warning(f"Invalid pref rank '{student[fac]}' for {roll}, fac {fac}.")
            student_prefs[roll] = prefs
            
        # --- 4. Allocation Logic (Cycle-based) ---
        student_allocation = {}  # Final map: {roll: fac_name}
        faculty_load = {fac: 0 for fac in faculty_columns} # Final count
        allocated_students_set = set() # Track allocated students

        # We will run ceil(N_students / N_faculty) cycles
        n_cycles = math.ceil(n_students / n_faculty)
        logging.info(f"Running {n_cycles} allocation cycles.")

        for cycle in range(n_cycles):
            logging.debug(f"--- Starting Cycle {cycle + 1} / {n_cycles} ---")
            
            # Get all students not yet allocated, still in CGPA order
            students_in_this_cycle = [
                s for s in students_data if s['Roll'] not in allocated_students_set
            ]
            
            if not students_in_this_cycle:
                logging.info("No more students to allocate. Ending cycles.")
                break # All students are allocated
            
            # Each faculty gets max one student *in this cycle*
            faculty_available_this_cycle = {fac: True for fac in faculty_columns}
            students_allocated_this_cycle_set = set()

            # --- 4a. Try to allocate based on preference (Pref 1 to N) ---
            for pref_rank in range(1, n_faculty + 1):
                for student in students_in_this_cycle:
                    roll = student['Roll']
                    # Skip if student already got allocated *in this cycle*
                    if roll in students_allocated_this_cycle_set:
                        continue
                        
                    # Get the faculty for this student's Nth preference
                    fac_name = student_prefs[roll].get(pref_rank)
                    
                    if fac_name and faculty_available_this_cycle[fac_name]:
                        # SUCCESS: Allocate!
                        student_allocation[roll] = fac_name
                        faculty_load[fac_name] += 1
                        faculty_available_this_cycle[fac_name] = False # Fac is now full for this cycle
                        students_allocated_this_cycle_set.add(roll)
                        allocated_students_set.add(roll) # Add to global allocated set
                        logging.debug(
                            f"  Cycle {cycle+1}: Allocated {roll} (CGPA: {student['CGPA']}) "
                            f"to {fac_name} (Pref {pref_rank})"
                        )

            # --- 4b. Force-allocate remaining students in this cycle ---
            # These are students whose preferences (1-N) were all taken
            # by higher-CGPA students *within this same cycle*.
            remaining_students_in_cycle = [
                s for s in students_in_this_cycle 
                if s['Roll'] not in students_allocated_this_cycle_set
            ]
            
            # Get faculty who *didn't* get anyone this cycle
            available_faculty_slots = [
                fac for fac, avail in faculty_available_this_cycle.items() if avail
            ]
            
            for student in remaining_students_in_cycle:
                roll = student['Roll']
                fac_to_assign = None
                
                if available_faculty_slots:
                    # Assign to the first available faculty slot
                    fac_to_assign = available_faculty_slots.pop(0)
                else:
                    # This should only happen if n_students_in_cycle > n_faculty
                    # (e.g., last cycle) or if all slots were filled by prefs.
                    # As a fallback, assign to the *overall* least loaded faculty.
                    logging.warning(
                        f"  Cycle {cycle+1}: No free faculty slots for {roll}. "
                        "Assigning to overall least loaded."
                    )
                    # Sort by load, then alphabetically to break ties
                    least_loaded_fac = sorted(faculty_load.items(), key=lambda item: (item[1], item[0]))[0][0]
                    fac_to_assign = least_loaded_fac
                
                # Perform the forced allocation
                student_allocation[roll] = fac_to_assign
                faculty_load[fac_to_assign] += 1
                students_allocated_this_cycle_set.add(roll)
                allocated_students_set.add(roll) # Add to global allocated set
                logging.debug(
                    f"  Cycle {cycle+1}: Force-allocated {roll} (CGPA: {student['CGPA']}) "
                    f"to {fac_to_assign} (Forced/Least Loaded)"
                )
        
        logging.info("Allocation process complete.")
        logging.info(f"Final faculty load: {faculty_load}")
        
        # --- 5. Format Output DataFrame ---
        # Map the allocations back to the original (unsorted) DataFrame
        df_original = df.copy()
        df_original['Allocated'] = df_original['Roll'].map(student_allocation)
        
        # Select only the required columns
        output_columns = ['Roll', 'Name', 'Email', 'CGPA', 'Allocated']
        # Handle case where some original columns might be missing
        final_cols = [col for col in output_columns if col in df_original.columns]
        df_alloc_final = df_original[final_cols]
        
        return df_alloc_final, faculty_columns

    except Exception as e:
        logging.error(f"Error in perform_allocation: {e}", exc_info=True)
        st.error(f"An unexpected error occurred during allocation: {e}")
        return None, None

# --- Main Streamlit App ---
def main():
    st.set_page_config(layout="wide")
    st.title("Nitin provide the BTP/MTP Faculty Allocator 🎓")

    st.info("Upload your 'input_btp_mtp_allocation.csv' file to begin.")
    
    uploaded_file = st.file_uploader(
        "Choose a CSV file", 
        type="csv",
        help="Input CSV must contain 'Roll', 'Name', 'Email', 'CGPA', followed by faculty preference columns."
    )

    if uploaded_file is not None:
        try:
            # Read the uploaded file
            df_input = pd.read_csv(uploaded_file)
            df_for_stats = df_input.copy() # Keep an original copy for stats
            
            st.success(f"Successfully loaded '{uploaded_file.name}'.")
            
            # --- Perform Main Logic ---
            with st.spinner("Running allocation..."):
                df_alloc, faculty_cols = perform_allocation(df_input)
            
            if df_alloc is not None and faculty_cols:
                st.balloons()
                st.success("Allocation Complete!")
                
                # --- Calculate Stats ---
                with st.spinner("Calculating preference statistics..."):
                    df_stats = calculate_stats(df_for_stats, faculty_cols)

                # --- Display Results ---
                col1, col2 = st.columns(2)
                
                with col1:
                    st.header("1. Allocation Results")
                    st.dataframe(df_alloc)
                    csv_alloc = to_csv(df_alloc)
                    if csv_alloc:
                        st.download_button(
                            label="📥 Download Allocation CSV",
                            data=csv_alloc,
                            file_name="output_btp_mtp_allocation.csv",
                            mime="text/csv",
                        )
                
                with col2:
                    st.header("2. Faculty Preference Stats")
                    st.dataframe(df_stats)
                    csv_stats = to_csv(df_stats)
                    if csv_stats:
                        st.download_button(
                            label="📥 Download Stats CSV",
                            data=csv_stats,
                            file_name="fac_preference_count.csv",
                            mime="text/csv",
                        )

        except pd.errors.ParserError:
            logging.error("Failed to parse CSV. File might be corrupt or not a CSV.")
            st.error("Failed to parse CSV. Please ensure the file is a valid CSV.")
        except Exception as e:
            logging.error(f"An error occurred in main: {e}", exc_info=True)
            st.error(f"An unexpected error occurred: {e}")

if __name__ == "__main__":
    main()
